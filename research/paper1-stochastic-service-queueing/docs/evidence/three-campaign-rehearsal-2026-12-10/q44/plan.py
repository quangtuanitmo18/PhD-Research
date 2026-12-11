import json, sys
import paper1, paper1.nvidia_commands as c, paper1.nvidia_replacement as r
runs = json.load(open(sys.argv[1]))["runs"]
print("paper1:", paper1.__file__)
try:
    print("release_root:", r._repo_root())
    print("nvidia_commands.replacement_plan:", c.replacement_plan(runs))
    print("nvidia_replacement.replacement_plan:", r.replacement_plan(runs))
except Exception as e:
    print("REFUSED", type(e).__name__, str(e)[:300])
