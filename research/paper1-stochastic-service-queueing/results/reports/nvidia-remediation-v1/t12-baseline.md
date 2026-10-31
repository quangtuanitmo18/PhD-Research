# Task T12 Pre-Implementation Baseline & Read-Only Audit (`T12.0`)

**Date:** 2026-10-27
**Task:** `T12` — Independent Release Audit and GPU Rental Gate (`G1 OFFLINE_VERIFIED`)
**Implementation Plan:** `docs/plans/2026-10-27-t12-independent-release-audit-gpu-gate-implementation-plan.md`
**SDD Directory:** `/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t12-independent-release-audit`
**Git HEAD:** `1fdec1afa06f303742ef4fa4b3ec9b8defa7aa10`

---

## 1. Executive Summary & Prerequisite Audit

- **Scope:** Independent release audit and programmatic gate verification across all 21 remediation requirements (`R01`–`R21`), covering Tasks `T0` through `T11`.
- **Gate Invariants:** Establishing Gate `G1 OFFLINE_VERIFIED` while strictly enforcing `G0 SAFE_BLOCKED` against unauthorized GPU runs and maintaining `G2`–`G5` as pending live gates (`scientific_acceptance = False`).
- **Tracked Files in release.json:** `77` files verified 100% against recorded SHA-256 digests in `environment/nvidia/release.json`.
- **Pre-existing Test Files:** `67` test files verified across `tests/`.
- **Protected Historical Checkpoints:** `8/8` checkpoints verified 100% byte-identical against `docs/decisions/2026-10-16-nvidia-remediation-baseline.md`.

---

## 2. Protected Historical Checkpoints (8/8 Byte-Identical)

| Checkpoint File | Pinned SHA-256 | Actual Computed SHA-256 | Match |
|---|---|---|:---:|
| `configs/protocol-v1.toml` | `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` | `34fcbdb333fd5b1bb4eeeb62e702931a1bb250c9bb68d5e5373408a2e6dff1c0` | **MATCH** |
| `configs/wp2a-mac-pilot-v1.toml` | `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc` | `1c7c6d6991c0af5529b6d7c704673084f576712ba3458db66621b9d339b282cc` | **MATCH** |
| `configs/nvidia-campaign-v1.toml` | `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` | `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` | **MATCH** |
| `results/derived/mei-v10-mlx-instrumented-v1/timing-rows.jsonl` | `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194` | `aa8d2e4e04d77fe51d39d3a5cac152645a673f27595f52f5f580dbaa79d04194` | **MATCH** |
| `results/derived/mei-v10-mlx-instrumented-v1/manifest.json` | `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6` | `7e2f2df7bb40d76fde2fec90d5f499436505ca22fb1e85e3c7e7521bc75cd4a6` | **MATCH** |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/results.json` | `ea31f056da17e148e5d96bc350058ef16f7561620d1082ac5fbe005d3eb3518b` | `ea31f056da17e148e5d96bc350058ef16f7561620d1082ac5fbe005d3eb3518b` | **MATCH** |
| `results/reports/2026-10-12-v10-engine-residence-diagnostic/predictions.jsonl` | `578475951822057ddf98109de8dfb3af6577bfe573a830eb64d48a0c6bf0a151` | `578475951822057ddf98109de8dfb3af6577bfe573a830eb64d48a0c6bf0a151` | **MATCH** |
| `environment/nvidia/release-assets-v1/manifest.json` | `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b` | `ae468d4dee39dae357166091bbae0f31d7f909d031c5148b896866ab7c640d1b` | **MATCH** |

---

## 3. Core Read-Only Artifacts

| Artifact | Expected SHA-256 | Computed SHA-256 | Match |
|---|---|---|:---:|
| `environment/nvidia/release.json` | `41d0e18a6e89e1fe53e51a1bd8a2a2a5cb1599b3d65257d4c7a09aeb63b423ac` | `41d0e18a6e89e1fe53e51a1bd8a2a2a5cb1599b3d65257d4c7a09aeb63b423ac` | **MATCH** |
| `manuscript/paper1_ru.tex` | `430b722e59bdfa0d83a564eecaf25c61a8cd18c970542db6ff70e1d280963349` | `430b722e59bdfa0d83a564eecaf25c61a8cd18c970542db6ff70e1d280963349` | **MATCH** |
| `manuscript/paper1_ru.pdf` | `ac7b9576d9781f8d97c88cf5e229ea1617f7abd48b7192cd40682e8544b75839` | `ac7b9576d9781f8d97c88cf5e229ea1617f7abd48b7192cd40682e8544b75839` | **MATCH** |

---

## 4. Release Inventory Tracked Files (`77` Files)

All files listed below are tracked in `environment/nvidia/release.json["file_digests"]` and verified bit-for-bit:

| File Path | SHA-256 Digest | Status |
|---|---|:---:|
| `README.md` | `6bc39631697641b74ab429722003b835d06b2616cf93306f1db34d087acdad23` | **VERIFIED** |
| `analysis/__init__.py` | `b28f57f1c87d75ba21a2c1f113dd24fbae80f88b5920ebceba029bc5fec651cc` | **VERIFIED** |
| `analysis/main/__init__.py` | `7e1d1e512cfd4e34073abfec717acba390217d26efa5991922e5c3345256ca2a` | **VERIFIED** |
| `analysis/main/evaluate.py` | `ae56419a004d694675f1d6196478c788440fe007324d5cf2d421b34199798389` | **VERIFIED** |
| `analysis/main/length_model.py` | `51aafdfd7760662f7cd5f0bacc572deb21afe2dbacd082e271a66671ef150ed8` | **VERIFIED** |
| `analysis/main/probability_scores.py` | `5b26666900f5ff754295522b54da589609fd60f82f801432a2bdec7b27d7a2b3` | **VERIFIED** |
| `analysis/main/queue_models.py` | `1778ae33d616ad86374fe8601f44a5eeb8b4ffe04ef518a13df1666950cfc737` | **VERIFIED** |
| `analysis/main/service_model.py` | `c217d26d5bd897ce12babb9425742e8a6c140ec849507cc012d840d7e730f19d` | **VERIFIED** |
| `analysis/main/uncertainty.py` | `012423ca7a95b0546126298e3c05c17799e23135ef2e0352f72fc7a0c1eb65cb` | **VERIFIED** |
| `configs/nvidia-campaign-v1.toml` | `8c19724fdb20e79bb1918b65eb383486ce46af3ff303bba6bea2075577c62a21` | **VERIFIED** |
| `environment/nvidia/Dockerfile` | `c76be352d9a77939ce9fe6ac7f8a2dd0ccf5a84295e93cffb3070a6a7b1fef51` | **VERIFIED** |
| `environment/nvidia/OPERATOR_HANDOFF.md` | `5de845b4d2f2cb83b576952c4208381665b56aab9059bb6c2659cbe797bd0317` | **VERIFIED** |
| `environment/nvidia/build-release.sh` | `48c13fa70d07531456cd348fd2e94645a7a3f33d9ca929e40afb75d66780425d` | **VERIFIED** |
| `environment/nvidia/entrypoint.sh` | `e389a5af3f0a31299c768be10a56ade02e6b3d6603f03ce9bcdd498b3a377d42` | **VERIFIED** |
| `environment/nvidia/prepare-operator-inputs.py` | `c861adfb62423fe6f677cfd75122eef92c9b472e51cf06ef3fed8c35989b89e6` | **VERIFIED** |
| `environment/nvidia/session.env` | `4884592ad6be9702f76e4b3549ea99f9c7fb0418e092e34268b74beb785fe210` | **VERIFIED** |
| `experiments/patches/vllm-0.25.0-admission.patch` | `2b965f086101b3cd844f9cdbf0ca9f5aa3a6e49cc465f5d3f475bd1d1f2694fb` | **VERIFIED** |
| `pyproject.toml` | `bb3e63ade78dc3f77c269a190a741acee99a783c3134b5d6d75b0dc8db7744da` | **VERIFIED** |
| `src/paper1/__init__.py` | `91447944015cec709e8aa7655f7e9d64e1e4508e7023a57fe3746911c0fc6fed` | **VERIFIED** |
| `src/paper1/arrow_schemas.py` | `87c7d0d209ba597b23e4315142f09d7e160564c1bdf9b13b98bb6a2179edaafb` | **VERIFIED** |
| `src/paper1/artifacts.py` | `bbd2ce57ba0c21c9ef7cbd3fe928a1d9e6f3d3d46714dd7227b15b6c3f0168ba` | **VERIFIED** |
| `src/paper1/backends/__init__.py` | `7213ba1554cc960707bc54ef14a35a89b20e0591643467f41ed17be2d722db11` | **VERIFIED** |
| `src/paper1/backends/base.py` | `da04f85e760a90ec39019978ed9cf51f326368a34b755a8f826594b8fec47965` | **VERIFIED** |
| `src/paper1/backends/openai_stream.py` | `5f93f779133666083a8cade0beedf7998661cff78f4cd49b630429994cd4f001` | **VERIFIED** |
| `src/paper1/cli.py` | `e1c3a09fd30fbf352c6faadde346c394a499bb9648f7b3e4d2e670859480bc48` | **VERIFIED** |
| `src/paper1/e0.py` | `556c62ebd686744f58abde90d93d81231695b36a6290a5c93ed204cf85dd8720` | **VERIFIED** |
| `src/paper1/engine_event_artifacts.py` | `743e3bf81c0f906028742a0cf15185d5bfa0cc791621a86956273a94aa706754` | **VERIFIED** |
| `src/paper1/engine_event_commands.py` | `06508a18836e46b1b3673eda1d3c900502a573ce46356128effab9adcbc5e5d3` | **VERIFIED** |
| `src/paper1/engine_event_runtime.py` | `ea78bb7174281d7cc10b8df06daa9eeeeedec0ff89b55bab83169ccee0f97931` | **VERIFIED** |
| `src/paper1/engine_event_smoke.py` | `1fbedbba52bdd539f85faa7837148295fc086df89ae74d1ad5485e0618b5faf7` | **VERIFIED** |
| `src/paper1/engine_event_source.py` | `46062d823f87b539e7f448a79a2ef953701401cd75e487fdc5f9f1644456db25` | **VERIFIED** |
| `src/paper1/engine_event_validation.py` | `869e0aab88098b6f6a6b66b8f08a507990b59dd09079bfbd6523b69565f6889e` | **VERIFIED** |
| `src/paper1/engine_event_workers.py` | `7e40e28e467b053892bacd48c03c9d3cf56e8d5a888f8645edfe1714e2f147d3` | **VERIFIED** |
| `src/paper1/engine_event_workload.py` | `138051dfdb0ecc5e8cbf881044b4b5daabe93844bbbcf92bd155780dcc7929a1` | **VERIFIED** |
| `src/paper1/engine_overhead_aggregate.py` | `8c2ee3f3fff7a7b9f542a778b79713ed56997ef7ddd4e9ace8c502c9481329ac` | **VERIFIED** |
| `src/paper1/engine_overhead_analysis.py` | `1251a6b6ca8282e3dadf2fcd774af7e660d8c704b11bcafd498e03e5d00c6574` | **VERIFIED** |
| `src/paper1/engine_overhead_artifacts.py` | `fa9fe27a96ba7a3d21cbcbd34206088418653b34c4824d7934f7623710635d5c` | **VERIFIED** |
| `src/paper1/engine_overhead_client_worker.py` | `106debe41dc7d03f899c9daf41dcc8d3c1f528481688a4435cf3293fcb48618f` | **VERIFIED** |
| `src/paper1/engine_overhead_collection.py` | `25d552ca12a36638a12f1a32671cdbeb06f54b711dee46d33fc56d5a4f7f190e` | **VERIFIED** |
| `src/paper1/engine_overhead_commands.py` | `cca04b4a47be4a52de297c9bfc4324d8bb391bc2c5b840ccb0df3a032836b10c` | **VERIFIED** |
| `src/paper1/engine_overhead_condition_validation.py` | `8e4ff601f9a54e082fcccf7908fcec98944e6a261925758b5fe26fbfd56f65b4` | **VERIFIED** |
| `src/paper1/engine_overhead_environment.py` | `bc65f8a736ea9f8c36d43c4e7a1e3ea71e2274ba1c407918104e1787d0d1a93f` | **VERIFIED** |
| `src/paper1/engine_overhead_evidence.py` | `2e66f33b51bd4c45c3baec3a14ac2df39c16ebfe95388034beaa97ca34540e0d` | **VERIFIED** |
| `src/paper1/engine_overhead_lifecycle.py` | `f005300adca73532526f84bf15c30d513a87dff26caa6ae1b95bf76f5137a9b3` | **VERIFIED** |
| `src/paper1/engine_overhead_lifecycle_worker.py` | `a40d622bb96e807769bde54eeb5ef016f7e9b856c06fb8f5cffa745626811d3d` | **VERIFIED** |
| `src/paper1/engine_overhead_prepare.py` | `b0ab03708d0bc43c56b85f7fe5383911ef85d6ebe1cf421c64f092bc2a0d59c3` | **VERIFIED** |
| `src/paper1/engine_overhead_reports.py` | `e0f5d974da9263cbde9aa997d0e63bf12e61534eb6a48653bc44ae330278caf2` | **VERIFIED** |
| `src/paper1/engine_overhead_server_worker.py` | `cf2f6797ca7e164b0ac9bf36486f2a2bd4d51c954246efdbced65742ccff29aa` | **VERIFIED** |
| `src/paper1/engine_overhead_source.py` | `67d96deff397f7deec747a7065733a86e67baf1fa195e9ad55648b489632c323` | **VERIFIED** |
| `src/paper1/engine_overhead_workload.py` | `f04b77e5ac0cda35ecdc13d5c083eb2eedf38e2437619d225f42a56b09c43b8a` | **VERIFIED** |
| `src/paper1/json_evidence.py` | `ca081dcf8a2d644c69e425682deaee2a9cd96d494c5b5f2a528b6f2e588948b4` | **VERIFIED** |
| `src/paper1/latency.py` | `0805604c847b75f1f6afdcdd7746c01e5f272d825725a6d4a2f713c4b2bdd4d3` | **VERIFIED** |
| `src/paper1/mlx_instrumented_timing_export.py` | `797b0399d15bef26f03439d667d3e5a400e26ba017bbb462e85021a75a2d6175` | **VERIFIED** |
| `src/paper1/nvidia_calibration.py` | `4400cb79af3dae67007674ad6f7508ccfe2b7c69fa291fed433f64ef23ec9b37` | **VERIFIED** |
| `src/paper1/nvidia_campaign.py` | `74694f746703fb11db2727b0e30742fa91356e6b5c5f6fea2f7e8545fad51006` | **VERIFIED** |
| `src/paper1/nvidia_commands.py` | `7d1f6081ac79b8d8770ae44bb710440c20c1c74bdcdebdf09c77ff33f07b903d` | **VERIFIED** |
| `src/paper1/nvidia_contract.py` | `4a328ef9158b3cec44bcac10a5fb8a3d4bccb1a5da56634cb41517820b0c2456` | **VERIFIED** |
| `src/paper1/nvidia_evidence.py` | `0a0041271eb407ea8e999d2c2d2c2dbb0caa1b74753668fccf968c2bed2edd9a` | **VERIFIED** |
| `src/paper1/nvidia_qualification.py` | `6096ae3d2a2824ec80acd9eb50d137ede1c21e20c5560a55077be335eb7ee0dd` | **VERIFIED** |
| `src/paper1/nvidia_release.py` | `84af18020a6a263fa40b01ef96777e71f58f1ae9d4ddbbe23a55618eaa9f1fc7` | **VERIFIED** |
| `src/paper1/nvidia_runtime.py` | `7fb2a7dd9b2e3418094da8784a1b94f8c363f6a19b47b3e50c3bade38ccde9eb` | **VERIFIED** |
| `src/paper1/nvidia_workload.py` | `34f7db32e663ca1c958530bec9e075f99d46b520e34911ea5c40e2c6c0c3bbde` | **VERIFIED** |
| `src/paper1/pilot.py` | `49714b7a1c7b67cde8eacfd2e5ed5fc839358c39d9c5ad29663b6a3d399dc6f9` | **VERIFIED** |
| `src/paper1/pilot_config.py` | `190a4a027d0d102e42e8b5f9e5c18c851916b006489d5df04e73aeff5f5e9885` | **VERIFIED** |
| `src/paper1/pilot_report.py` | `d60b0f1b9aaa2ace850fd825b79e1fff245590e2957792288fb523c5153a1f4c` | **VERIFIED** |
| `src/paper1/pilot_validation.py` | `3331054982fea199fdc71bb268e04f08f365a75202f0075add7fbb1279983ee5` | **VERIFIED** |
| `src/paper1/pilot_workload.py` | `cd1892081f921b5e8c93e99d66f2d1f2d85e550452fb13681529b76d2e62f53e` | **VERIFIED** |
| `src/paper1/protocol.py` | `a8117d44e08fbd3a46774a2d2ef63867f1533d93d1ce7b12ff347a98db05271c` | **VERIFIED** |
| `src/paper1/readiness.py` | `4f0b4dc4b650c30ca1d2faee7821dc258f0f22cbf7feeda92aaedce14f5d3580` | **VERIFIED** |
| `src/paper1/records.py` | `b6db6f5d674e71f4bc9b1fe73bfbe05a2bee578e5575ae4367e87567c991bd79` | **VERIFIED** |
| `src/paper1/runner.py` | `0856f263ab805c77da47ce889bc67022a6632b40f03c3464fbeba1a06fc3c4a0` | **VERIFIED** |
| `src/paper1/storage.py` | `8cbdceaf10535f262ce282c4ddc44f992300287496c465e96fefbfe35467ed4a` | **VERIFIED** |
| `src/paper1/telemetry.py` | `2d3b25e8bf0f29cec43c85038f1824f862abcc405327316a459411a363f526d5` | **VERIFIED** |
| `src/paper1/tokenization.py` | `3fbe4f2feef5beb04de26f9e7a871bb41949a7d775e106696df265eeb5adf549` | **VERIFIED** |
| `src/paper1/vllm_admission.py` | `b68bef377932da609b9b775521232c79202fa575efe47872c1de60a7f287307f` | **VERIFIED** |
| `src/paper1/workload.py` | `e7ffcbfcc725df325839e797a02642d5086ccd2fca96016a4a709ea509bf7b08` | **VERIFIED** |
| `uv.lock` | `10ccc9f9f9b5a096326ece5b1a7f3228817049f5b174ff4452b4f5e735f30feb` | **VERIFIED** |

---

## 5. Pre-Existing Repository Test Files (`67` Files)

All test modules present prior to the creation of `tests/test_nvidia_remediation_audit.py`:

| Test File Path | SHA-256 Digest |
|---|---|
| `tests/analysis/test_evaluation.py` | `1da95c429bf4519b1955f5022f3ddba045b53afb2ffcd64c4a8ff3fc2bf9569f` |
| `tests/analysis/test_length_model.py` | `8b733082a4e65571cf6460d2dc6fa80936b293e1bb90f555ba90d3cfd0c7badd` |
| `tests/analysis/test_probability_scores.py` | `af52fad6af29360a472afec29b861f48e881283f81dfb097f55c62de72a5f8ac` |
| `tests/analysis/test_queue_models.py` | `ee0ff92ef95100021e5b9afc0e6a193c8f5df4fdd36e4be867052fd2e9b37b42` |
| `tests/analysis/test_service_models.py` | `b62e0ce58b3fb0339a1cfabf27ec84c82a8981bc9a72386baddde5601ac94e24` |
| `tests/analysis/test_uncertainty.py` | `28ec3096f341af4a9fb0af008fc13a07635dd93e8009538759e970b4a4e06390` |
| `tests/backends/test_openai_stream.py` | `5178303c06c951ecde0be416fb4f3233697de834ea3762af8fab6820a8321e98` |
| `tests/test_arrow_schemas.py` | `94835fc6825d06cc882b2e57a09d98a5fdf720ea90826eaea0f403c3405c2383` |
| `tests/test_artifacts.py` | `6e5e4fa36bf56325d8215a7f1d9c76ce8e6d626bb697bf22ecb4bbefb1ca18e1` |
| `tests/test_cli.py` | `70c3c6735af5fdd357688f75ab196f32b147cce66ddd37c5d47c77c44a01b176` |
| `tests/test_e0.py` | `c9514743aea3a858a72db7c558375e80e8f6e0201efd9dd3a5dd78c693243672` |
| `tests/test_engine_event_artifacts.py` | `7304ad91e663eebb5f8ca780fc9bc3839676b5a3847c963768f75c0bb6755611` |
| `tests/test_engine_event_commands.py` | `c16f8b065fe54963ad9d2ff2086f25816299ae3d691a07f6f6bcb99bc245e92b` |
| `tests/test_engine_event_final_review.py` | `2c14fb3e80877c562dc0f07c9d9e17714a7d06ded9683f333c148f069612d1ed` |
| `tests/test_engine_event_hooks.py` | `a666c3a9f11486b322dd231a9420649a21e084d027f928856adaf34bd56eae60` |
| `tests/test_engine_event_launcher.py` | `56722a833725e3632c3cd5e0084264de67c06289d5b7104951b924e868740a8f` |
| `tests/test_engine_event_runtime.py` | `f2673926fc2c677bd5e86e5082ad9a0ceb0b41553de483784ad5a9f61ffcdd76` |
| `tests/test_engine_event_smoke.py` | `ea7807ec604f11d3db0035b59ac0f37dddc1004e3cd5583e67602f4d7d515eb9` |
| `tests/test_engine_event_source.py` | `b9febfee3dcf50568a74325fb052abcc8ce3ff9385f71074f0c7eae50a9018a2` |
| `tests/test_engine_event_validation.py` | `73f3cebc02b808469de800edc5ecca1c57cb44ab1b8dbc13d39f5e14b7c39b69` |
| `tests/test_engine_overhead_aggregate.py` | `7b69447e48bad5759e61875c2692838eef3ac5216b583f4049b0a56aa2520042` |
| `tests/test_engine_overhead_analysis.py` | `8b8287a5c74fec19f3c9f08def1a200c74ee88225f6a3875e36668b2d19c229c` |
| `tests/test_engine_overhead_artifacts.py` | `068633001d894982d446a9c31ed9047c06867a5394497418d876500eeea704b4` |
| `tests/test_engine_overhead_child_environment.py` | `b0a94e14a2aa12a4617568f59e91ca4894ba802618f78ad498677f3c9a6f423f` |
| `tests/test_engine_overhead_client_worker.py` | `0f7fc7fd1f4c5872c16ddc47401054eb7e53e3ede8f8dde9a1c5b78519f4f36b` |
| `tests/test_engine_overhead_collection.py` | `0c4d0c19545eaaf91f0cec779ecf92cd109f241ed032e7091bb57616ca18fdc9` |
| `tests/test_engine_overhead_commands.py` | `3aafe2e38835343229eb99316c0e8be454934618a3cd7010a020006f2e077950` |
| `tests/test_engine_overhead_condition_validation.py` | `e37148cdc8487c803da2673816e5bd41847e0621862bc608633e67c58861850b` |
| `tests/test_engine_overhead_evidence.py` | `130314bf6243a9c1313777238caabf559c1b11141d68754561e3dc8ed95cb349` |
| `tests/test_engine_overhead_lifecycle.py` | `3d89882e8d9232681bffcbec290fc782526293b23617bff46e8a51ed04586dd9` |
| `tests/test_engine_overhead_lifecycle_worker.py` | `c6ed2a7e15c2834aa3b535bfe9b807fb5950b5e807c334f02205b7ae1f75a011` |
| `tests/test_engine_overhead_prepare.py` | `8e9fb12c5d910c310b8123da756779ee4179376f94cbab0f56708969360021e4` |
| `tests/test_engine_overhead_process_runner.py` | `15af31c15d5f126a374312d455045ddfd15f3d8d176a74a9c3a3a7e8fd0db340` |
| `tests/test_engine_overhead_reports.py` | `40d18780faec5a9cbf061a11b58aab712734a15b2042d434752e6b60f0445cdd` |
| `tests/test_engine_overhead_server_worker.py` | `fc4ee5711f0ecd8ddaa225491118471ee7257b0db70e60d2cd324faebdc3d192` |
| `tests/test_engine_overhead_source.py` | `43beb2114300f9d3801774cce48920e34ea6d7e16ec08aea940ba8081ade0640` |
| `tests/test_engine_overhead_supervisor.py` | `34676fbaebf626c345e561ab19f683279c54bdba79eed62d31c8307358b06851` |
| `tests/test_engine_overhead_workload.py` | `8c213f041c9e413a085c377b0fa9c413b60a606e0f9826c82f8a0cf0b7f82043` |
| `tests/test_latency.py` | `d84e8b3b45603549af8122e4de6f6f29e79855f9a0c6c21a25de78534a57602b` |
| `tests/test_mlx_instrumented_timing_export.py` | `fee6cdd4a9987f87e5cd26cb610f8c2ff273df26a6abfe64b774633a022c6958` |
| `tests/test_nvidia_calibration.py` | `3728a95aa1a8af91ba9a3f91a304dba449a51c586aadf03697482d1a11130f21` |
| `tests/test_nvidia_campaign.py` | `f1f37dfba0d55a8a17832981fb30affd7ada1720c50876e8b77ab498d35f9527` |
| `tests/test_nvidia_contract.py` | `f1f4f64fdb45df2572a0f4bb4f90b70d94fc68f3899dd81cf27014b19ecb594e` |
| `tests/test_nvidia_evidence.py` | `3516cae8617fbe8924050f2813051e769c9b998eaf034846230152b9c64180f1` |
| `tests/test_nvidia_operator_workflow.py` | `b2f859d0f0078b54dad4ee4933ac6dc6809e29eb1ec15003518667468d13a5d4` |
| `tests/test_nvidia_qualification.py` | `84958220f22ef85a63161fa3bb56b8c01e21729adc441fb12f89e8798cd4d053` |
| `tests/test_nvidia_release.py` | `5aa06e7a3c5ee65559e79ff55959302c7644dd93d5abffa7dcfb85482380e5d6` |
| `tests/test_nvidia_release_integration.py` | `dbacfbc798d439bd07af695c7f5367afb3d8faaa4ac9b06bf5d35ebc2e110400` |
| `tests/test_nvidia_runtime.py` | `801d961271fbd9ffada377f9590756a4f3367ee65d70ce49d39cb636f9cc2780` |
| `tests/test_nvidia_workload.py` | `ec4091244f217a603acb51fb72678e580de0706312db2240a2ba7640fa399ee7` |
| `tests/test_package.py` | `5a9658c1b22af13bd65a4b6f0ff6bdf8849392a59f380948ad2d689738e5475c` |
| `tests/test_pilot.py` | `3ea9f42abd0570088681fd9f7876eb2aa50f63f00ade8947a3ff6bd6088a6b3f` |
| `tests/test_pilot_config.py` | `f6f0f57794c4242072c121c4385fa830cc1a673e3edc580076962a089b1cb133` |
| `tests/test_pilot_report.py` | `0f3a95ea3b1cf558f956bdd2156ee321b3a5f1bfdc9aa7ffb4dd637d300d6944` |
| `tests/test_pilot_validation.py` | `7be96854f15a84f04445a8bd51920c78ebb74ecfe4d053715e7047b71ed7b177` |
| `tests/test_pilot_workload.py` | `7cb9db79227eb081d5f8b986d10bd424473adcf04d8f034b2aa139df4b573f76` |
| `tests/test_protocol.py` | `55b83df7d3f6453185efe3160478f3b8abb1fd17f1402a1f09e138e2f28eb6d5` |
| `tests/test_readiness.py` | `192f9b7ef8004b5ae804a27c7946534564d4e78f4ce25482a4623546fb40b8bf` |
| `tests/test_records.py` | `be440f9af63d475910f31c36d0343d624dc88a0f0d72591d64b2a5d19289eebf` |
| `tests/test_runner.py` | `7b71e119f1cf6809c440a4316ed65755439e7f99e602b15135f60a04ac43cdab` |
| `tests/test_storage.py` | `cd5a7459ac2b714912427ef1e5c5c43b69ee2d38219a4dbb00f96a882e60a458` |
| `tests/test_telemetry.py` | `a96714e0273f23896021d7080c0dcc44ed4e02ede28c63ba52c8468e425d5fe9` |
| `tests/test_tokenization.py` | `382c6a8748d99ef4a8a20c036ca65022a6f2823fb2b8833f9fe1641db53701a2` |
| `tests/test_tokenizer_preflight.py` | `b664372af27a86356e7e78f6b7fc40b088435c4485c4c4d0cc0fc6fe4ba85dc6` |
| `tests/test_vllm_admission.py` | `baa9d876a6d9194f2dac7e6151026db512a7f6c354233b4ff9c6b3ff5fdafff4` |
| `tests/test_warmup_clock_contract.py` | `5fbbc4f7074c4ec54b643d80b7ca1a50f53a66724f12f822b69f7ddc4a4d26d6` |
| `tests/test_workload.py` | `dc8dc7f3efa445e86e1d82d98b78b83b5d90988ddfe60b76d2781422af8b1196` |

---

## 6. Pre-Edit Snapshot Preservation

The baseline copy of `docs/plans/2026-10-16-paper1-nvidia-review-remediation-plan.md` has been archived to:
`/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t12-independent-release-audit/baseline-files/2026-10-16-paper1-nvidia-review-remediation-plan.md`

The complete baseline digest JSON is recorded in:
`/Users/quangtuan/Workspace/University/PhD/.worktrees/paper1-wp0-wp1/.superpowers/sdd/2026-10-27-t12-independent-release-audit/baseline-sha256.json`
