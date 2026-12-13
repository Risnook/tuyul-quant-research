import sys
from dataset import prepare

if __name__=="__main__":
    bars,audit=prepare()
    if sys.argv[-1]=="research":
        from study import run
        run(bars,audit)
        from diagnostics import summarize
        summarize()

