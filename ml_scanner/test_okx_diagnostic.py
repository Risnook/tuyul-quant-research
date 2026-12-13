import io
import json
import time
import unittest
from email.message import Message
from unittest.mock import Mock, MagicMock
from urllib.error import HTTPError, URLError
from ml_scanner import okx_diagnostic as d
from ml_scanner.okx_source import Client as ScannerClient, Unavailable
from wallet_intelligence.engine import Client as WalletClient, Blocked, run

KEY = "private-test-api-key"
SECRET = "private-test-secret"
PHRASE = "private-test-passphrase"
RID = "12345678-abcd-4321-bcde-123456789abc"

def http_error(status=403, body=b'{"code":"50000","msg":"do not log"}', kind="application/json", request_id=RID):
    headers = Message()
    headers["Content-Type"] = kind
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return HTTPError("https://web3.okx.com/hidden?secret=never-print", status, "secret message", headers, io.BytesIO(body))

class DiagnosticTests(unittest.TestCase):
    def test_json_403(self):
        result=d.from_http_error("leaderboard/list",http_error(),(KEY,SECRET,PHRASE))
        self.assertEqual((result["http_status"],result["api_code"],result["request_id"]),(403,"50000",RID))
        self.assertEqual(result["classification"],"FORBIDDEN_JSON_RESPONSE")
        self.assertEqual(result["root_cause"],"UNCONFIRMED")
        self.assertNotIn("do not log",json.dumps(result))
        self.assertNotIn("never-print",json.dumps(result))

    def test_html_403(self):
        result=d.from_http_error("trades",http_error(body=b"<html>cloud blocked secret</html>",kind="text/html"))
        self.assertEqual(result["classification"],"FORBIDDEN_HTML_RESPONSE")
        self.assertIsNone(result["api_code"])
        self.assertNotIn("cloud blocked",json.dumps(result))

    def test_unknown_and_malformed(self):
        result=d.evidence("trades",403,{"Content-Type":"application/json"},b"{broken")
        self.assertEqual(result["classification"],"FORBIDDEN_UNKNOWN_RESPONSE")
        self.assertIsNone(result["api_code"])
        self.assertIsNone(result["request_id"])

    def test_redact_credential_and_injection(self):
        body=json.dumps({"code":"123456","requestId":RID,"msg":PHRASE}).encode()
        result=d.evidence("trades",403,{"X-Request-ID":"evil\n::error::"+KEY},body,(RID,"123456",PHRASE))
        self.assertIsNone(result["api_code"])
        self.assertIsNone(result["request_id"])
        self.assertNotIn(PHRASE,json.dumps(result))

    def test_body_id_and_retry_after(self):
        result=d.evidence("trades",429,{"Retry-After":"120"},json.dumps({"code":50011,"requestId":RID}).encode())
        self.assertEqual(result["classification"],"RATE_LIMIT")
        self.assertEqual(result["retry_after_seconds"],120)
        self.assertEqual(result["request_id_source"],"body.requestId")
        self.assertEqual(result["request_id"],RID)
        self.assertEqual(result["provider_action"],"STOP_NO_RETRY")

    def test_bounded_body(self):
        result=d.from_http_error("trades",http_error(body=b"x"*(d.MAX_ERROR_BYTES+100)))
        self.assertIsNone(result["api_code"])
        self.assertEqual(result["response_kind"],"JSON_UNPARSED")

    def test_scanner_stops_403_and_429(self):
        for status in (403,429):
            c=ScannerClient(time.monotonic()+30,(KEY,SECRET,PHRASE))
            c.opener=Mock()
            c.opener.open.side_effect=http_error(status)
            with self.assertRaisesRegex(Unavailable,"HTTP_"+str(status)):
                c.get("trades")
            with self.assertRaisesRegex(Unavailable,"HTTP_"+str(status)):
                c.get("leaderboard/list")
            self.assertEqual(c.calls,1)
            self.assertEqual(c.opener.open.call_count,1)
            self.assertEqual(c.diagnostic["http_status"],status)

    def test_wallet_probe_report_stop(self):
        c=WalletClient(KEY,SECRET,PHRASE)
        c.opener=Mock()
        c.opener.open.side_effect=http_error()
        report,_=run(c,"probe",123)
        self.assertEqual(report["blocker"],"HTTP_403")
        self.assertEqual(report["okx_diagnostic"]["request_id"],RID)
        self.assertEqual(report["calls"],1)
        self.assertEqual(report["paper_signals"],0)
        with self.assertRaisesRegex(Blocked,"HTTP_403"):
            c.get("leaderboard/list")
        self.assertEqual(c.opener.open.call_count,1)

    def test_http_200_api_rejection(self):
        for c,error in [(ScannerClient(time.monotonic()+30,(KEY,SECRET,PHRASE)),Unavailable),(WalletClient(KEY,SECRET,PHRASE),Blocked)]:
            response=Mock(status=200,headers={"Content-Type":"application/json","X-Request-ID":RID})
            response.read.return_value=b'{"code":"50000","msg":"never log"}'
            c.opener=MagicMock()
            c.opener.open.return_value.__enter__.return_value=response
            endpoint="leaderboard/list"
            with self.assertRaises(error):
                c.get(endpoint)
            self.assertEqual(c.diagnostic["api_code"],"50000")
            self.assertEqual(c.diagnostic["classification"],"API_OR_SCHEMA_REJECTED")
            self.assertNotIn("never log",json.dumps(c.diagnostic))
            with self.assertRaises(error):
                c.get(endpoint)
            self.assertEqual(c.opener.open.call_count,1)

    def test_network_error(self):
        c=ScannerClient(time.monotonic()+30,(KEY,SECRET,PHRASE))
        c.opener=Mock()
        c.opener.open.side_effect=URLError("private URL")
        with self.assertRaises(Unavailable):
            c.get("trades")
        self.assertEqual(c.diagnostic["classification"],"NETWORK_OR_RESPONSE_ERROR")
        self.assertNotIn("private URL",json.dumps(c.diagnostic))

if __name__=="__main__":
    unittest.main()
