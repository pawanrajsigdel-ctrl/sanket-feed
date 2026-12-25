import os, sys
sys.argv = ["feed.py"]
import feed
sheet = feed.nepse.getFloorSheet() or []
print("trades now:", len(sheet))
feed.publish_live_floor(sheet, every=0)
