import json,re
from pathlib import Path
root=Path.cwd(); raw=json.loads(Path('graphify-out/.pdf_text_b.json').read_text())
# Curated from the title, abstract and opening introduction text read in this run.
rows=[
('ReaLLM: Trace-Driven Large-Scale LLM Inference Simulation',['ReaLLM','Kernel profiling','Precomputed kernel library','Parallelism strategies']),
('SLIM: Saturation-Aware Lightweight Performance Modeling',['SLIM','Batching Configuration Advisor','DRAM bandwidth saturation','Attention decode kernels']),
('Interpretable Latency Model for Speculative Decoding',['Speculative decoding','Little s Law','Effective batch size','vLLM']),
('BYSTANDER: State-Aware Latency Prediction',['BYSTANDER','Fisher-Jenks grouping','Heterogeneous GPU pools','Small language model latency prediction']),
('FineServe: Global LLM Serving Workloads',['FineServe','Model-aware workload generator','Arrival dynamics','Token behavior']),
('LLM-Emu: Native Runtime Emulation',['LLM-Emu','vLLM','Profile-sampled latency','Synthetic output tokens']),
('Measurement Study of Edge Continuum Inference Trade-offs',['NVIDIA Jetson AGX Orin','Pareto-frontier analysis','Execution energy','Streamed-token delivery overhead']),
('Characterizing Prefill and Decode Regimes for Edge LLM Inference',['Raspberry Pi 5','NVIDIA Jetson Orin Nano','Thermal throttling','Prefill and decode regimes']),
('Robust KV Cache Management under Output Length Uncertainty',['Wasserstein distributionally robust optimization','KV cache reservation','Output token length uncertainty','Preemption risk']),
('AlignedServe: Prefix-aware Batching',['AlignedServe','Prefix-aware batching','GPU-Prefetch-For-GPU','CPU KV cache staging']),
('ExeGPT: Constraint-Aware Resource Scheduling',['ExeGPT','Round-Robin Allocation','Workload-Aware Allocation','Partial tensor parallelism']),
('AdaServe: SLO-Customized Speculative Decoding',['AdaServe','Speculate-select-verify pipeline','Speculation tree','Multi-SLO serving']),
('ALISE: Speculative Scheduling',['ALISE','Execution-time estimation','Priority-based adaptive memory management','KV cache quantization']),
('GoodServe: SLO-Aware Goodput Scheduling',['GoodServe','Bucket padding optimizer','Slack time estimator','Goodput-aware scheduler']),
('Cascade: SLO-Aware Latency Budget',['CASCADE','Per-request latency budget','KV cache hierarchy','Fairness across request classes']),
('Geometry-Aware Online Scheduling for LLM Serving',['Smallest Volume First','1-bit SVF','Spatio-temporal memory footprint','Memory-constrained scheduling']),
('TokenFlow: Responsive Text Streaming under Request Burst',['TokenFlow','Preemptive request scheduling','Token buffer occupancy','Proactive KV cache management']),
('inference-fleet-sim: Queueing-Grounded Fleet Capacity Planner',['inference-fleet-sim','M/G/c queueing','Discrete-event simulation','P99 TTFT SLO']),
('SpotServe: Serving on Preemptible Instances',['SpotServe','Kuhn-Munkres algorithm','Dynamic reparallelization','Stateful inference recovery']),
('RetryTrigger: Intelligent Inference Duplication',['RetryTrigger','LightGBM meta-model','Silent data corruption','Inference duplication']),
('ReaLM: Statistical Algorithm-Based Fault Tolerance',['ReaLM','Statistical ABFT','Error injection study','Error detection circuits']),
('Availability Risks of Production LLM Services under Unbounded Inference',['ThinkTrap','Unbounded inference','Service availability','Resource exhaustion']),
('Characterizing CPU-Induced Slowdowns in Multi-GPU Inference',['CPU underprovisioning','GPU underutilization','Tokenization latency','Kernel launch delay']),
('ShadowLLM: Resource-Efficient Hot Standby',['ShadowLLM','Risk-aware activation','Capability-aware pairing','Background shadow catch-up']),
('Concordia: Persistent-Kernel Checkpointing',['Concordia','Device-resident persistent kernel','Delta checkpointing','Append-only recovery log']),
('AnchorTP: State-Preserving Elastic Tensor Parallelism',['AnchorTP','Elastic Tensor Parallelism','Continuous Minimal Migration','GPU-resident state daemon']),
('Closed Queueing Networks in Semi-Markov Random Environments',['Closed queueing networks','Semi-Markov random environments','Mean field approximation','Bursty service processes']),
('Statistical Independence Aware Caching for LLM Workflows',['Mnimi','Statistical independence','LLM reference types','SpecFix']),
('MIST: Heterogeneous Multi-Stage Inference Co-Design',['MIST','Cross-vendor prefill-decode disaggregation','Event-driven simulation','KV storage co-design']),
('FATE: Future-State-Aware Scheduling',['FATE','CP-SAT frontier planner','Downstream execution state','State-conditional cost estimation']),
('OpRAG: Resource-Deterministic RAG Runtime',['OpRAG','Arrow zero-copy data plane','CPU tokenizer prefetching','Communication-aware execution graphs']),
('Scepsy: Aggregate LLM Pipelines',['Scepsy','Aggregate LLM Pipeline','Fractional GPU shares','Topology-aware placement']),
('HEXAGENT: Workflow- and Heterogeneity-Aware Scheduling',['HEXAGENT','Online-revealed workflow DAG','Workflow completion horizon','Heterogeneous prefill-decode placement']),
('TOPAS: Workflow-Aware Prefix-State Scheduling',['TOPAS','Prefix residency','Task-level aging','SGLang']),
('QueueBreak: Tail Latency Trace-to-Diagnosis',['QueueBreak','Queue Dominance Signature','Pre-execution waiting','Load-reduction intervention']),
('FlowGuard: Slack-Aware Overload Control',['FlowGuard','Remaining deadline slack','Resource-aware dispatcher','On-time workflow completions']),
('Cache-Conscious LLM Optimization for Microcontrollers',['Weight reordering','L1/L2 cache locality','Microcontrollers','Slow external memory']),
('Llama.cpp Backend on Rockchip NPU with Low-Bit Computation',['Rockchip NPU','Llama.cpp GGML backend','Hadamard transforms','INT4 quantization']),
('Blocking and Nonblocking API Gateways: Queueing Comparison',['Spring MVC','Spring WebFlux','Thread-per-request','I/O-bound API workloads']),
('AI Cluster Operations Using Telemetry SLI/SLO and Incident Management',['Telemetry','Service level indicators','Service level objectives','Incident management']),
('Local LLM Chatbot for Text Classification and Analysis',['Ollama','Local language models','BBC dataset','Sentence-BERT']),
('Ergodicity of a Single-Server Queue in Random Environment',['Ergodicity criteria','Fluid queue model','Discrete-time queue model','Lindley chain']),
('Asymptotic Analysis of Heterogeneous M/M/infinity in Markov Environment',['Markov random environment','Infinite-server queue','Asymptotic analysis','Multivariate Gaussian distribution']),
('Iterative Majorant Method for Conflict Flows in Random Environment',['Iterative majorant method','Stationary regime existence','Time-sharing queues','External environment averaging'])]
def norm(s):return re.sub('[^a-z0-9]','_',s.lower())
coverage=[]; ids={}
for ch in [4,5]:
 out=dict(nodes=[],edges=[],hyperedges=[],input_tokens=0,output_tokens=0)
 for i,x in enumerate(raw):
  if x['chunk']!=ch:continue
  title,cs=rows[i]; f=x['file']; stem=norm(str(Path(f).relative_to(root).with_suffix('')))
  ids[i]=[]
  for label,typ in [(title,'paper')]+[(c,'concept') for c in cs]:
   nid=stem+'_'+norm(label);ids[i].append(nid)
   out['nodes'].append(dict(id=nid,label=label,file_type=typ,source_file=f,source_location='PDF page 1, title/abstract and opening introduction' if i!=43 else 'PDF pages 1 and 6, introduction and English abstract',source_url=None,captured_at=None,author=None,contributor=None))
  for nid in ids[i][1:]:out['edges'].append(dict(source=ids[i][0],target=nid,relation='references',confidence='EXTRACTED',confidence_score=1.0,source_file=f,source_location='PDF page 1, abstract/introduction' if i!=43 else 'PDF pages 1 and 6',weight=1.0))
  coverage.append(dict(source_file=f,total_pages=len(x.get('pages',[])),status='partial',scope='Title, abstract and opening introduction; not full-paper semantic review',reviewed_text_prefix_chars=(4000 if i<11 else 3000 if i<22 else 2800),additional_scope='First 5500 characters reviewed' if i in [38,39,40] else 'Last 5000 characters reviewed including English abstract' if i==43 else None,parser='PyMuPDF',limitations='Equations, figures, tables and remaining full text were not reviewed; text parser emitted PDF syntax/XObject warnings on corpus'))
 # Cross-file links supported by complementary mechanisms, not asserted citations.
 pairs=([(2,11),(8,14),(13,14),(19,20),(0,5),(9,16)] if ch==4 else [(23,24),(24,25),(26,41),(26,42),(29,33),(30,34),(32,35),(22,30)])
 for a,b in pairs:out['edges'].append(dict(source=ids[a][0],target=ids[b][0],relation='semantically_similar_to',confidence='INFERRED',confidence_score=0.85,source_file=raw[a]['file'],source_location='PDF abstracts of both linked sources',weight=0.85))
 ns={n['id'] for n in out['nodes']};assert len(ns)==len(out['nodes']);assert all(e['source'] in ns and e['target'] in ns for e in out['edges'])
 Path(f'graphify-out/.graphify_chunk_0{ch}.json').write_text(json.dumps(out,indent=2))
 print(ch,len(out['nodes']),len(out['edges']))
Path('graphify-out/.coverage_b.json').write_text(json.dumps(coverage,indent=2))
