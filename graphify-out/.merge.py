import json
from pathlib import Path
from graphify.cache import save_semantic_cache
out=Path('graphify-out')
chunks=[out/f'.graphify_chunk_{i:02d}.json' for i in range(1,8)]
nodes=[];edges=[];hyper=[]
for p in chunks:
 d=json.loads(p.read_text())
 ids={n['id'] for n in d['nodes']}
 assert all(e['source'] in ids and e['target'] in ids for e in d['edges']),p
 nodes+=d['nodes'];edges+=d['edges'];hyper+=d.get('hyperedges',[])
new=dict(nodes=nodes,edges=edges,hyperedges=hyper,input_tokens=0,output_tokens=0)
uncached=out.joinpath('.graphify_uncached.txt').read_text().splitlines()
saved=save_semantic_cache(nodes,edges,hyper,root='.',allowed_source_files=uncached,prompt_file=str(Path('.codex/skills/graphify/references/extraction-spec.md').resolve()))
print('Cached',saved,'files')
cached=json.loads(out.joinpath('.graphify_cached.json').read_text()) if out.joinpath('.graphify_cached.json').exists() else dict(nodes=[],edges=[],hyperedges=[])
sem=dict(nodes=list({n['id']:n for n in cached['nodes']+nodes}.values()),edges=cached['edges']+edges,hyperedges=cached.get('hyperedges',[])+hyper,input_tokens=0,output_tokens=0)
out.joinpath('.graphify_semantic.json').write_text(json.dumps(sem))
ast=json.loads(out.joinpath('.graphify_ast.json').read_text())
seen={n['id'] for n in ast['nodes']}
merged=dict(nodes=ast['nodes']+[n for n in sem['nodes'] if n['id'] not in seen],edges=ast['edges']+sem['edges'],hyperedges=sem['hyperedges'],input_tokens=0,output_tokens=0)
out.joinpath('.graphify_extract.json').write_text(json.dumps(merged))
print('Merged:',len(merged['nodes']),'nodes,',len(merged['edges']),'edges')
coverage=[]
for p in sorted(out.glob('.coverage_*.json')):
 coverage.append({'worker':p.stem,'coverage':json.loads(p.read_text())})
out.joinpath('extraction-coverage.json').write_text(json.dumps({'scope':'All detected supported files; semantic extraction is scoped, not exhaustive. See per-file coverage.','token_usage':'Unavailable from worker tools; zero placeholders are not measured zero cost.','workers':coverage},ensure_ascii=False,indent=2))
