import json, pathlib, collections, math
CAMP = pathlib.Path('/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-rental1/analysis-extract-001')
OUT = pathlib.Path('/Users/quangtuan/paper1-results/nvidia-campaign-v4-pilot-rental1')
ASSET = CAMP/'workload'
def short(rid): return rid.replace('nvidia-campaign-v4-pilot-','')
def runs():
    for p in sorted((CAMP/'raw').iterdir()):
        yield p.name, p
def load_obs(run_id):
    d = json.load(open(CAMP/'raw'/run_id/'observations.json'))
    return d
