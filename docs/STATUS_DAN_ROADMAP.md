# Status Proyek dan Roadmap Menuju Versi Final

Dokumen ini adalah sumber utama untuk menjelaskan posisi **BeforeYouPromise** per
**18 Agustus 2026**. Audiensnya adalah tim pengembang, mentor, juri lomba, dan calon partner
manufaktur. Detail eksperimen tetap berada di dokumen per fase; halaman ini menyatukan kesimpulan,
batas klaim, dan urutan pekerjaan berikutnya.

## 1. Ringkasan eksekutif

BeforeYouPromise saat ini adalah **working engineering prototype** untuk membantu manufaktur
make-to-order memeriksa pesanan sebelum menjanjikan tanggal kepada pelanggan.

Alur utamanya sudah berjalan end-to-end:

```text
Upload CSV/XLSX produksi saat ini
              |
              v
Validasi dan canonical production state
              |
              v
Masukkan incoming customer order
              |
              v
Prediksi durasi + uncertainty guardrail
              |
              v
CP-SAT memverifikasi feasibility dan melindungi existing commitments
              |
       +------+------+
       |             |
      aman        tidak aman
       |             |
       |      solve bounded alternatives
       |             |
       +------+------+
              v
SAFE_TO_PROMISE / PROMISE_WITH_CHANGES /
DONT_PROMISE_THIS_DATE / LOW_CONFIDENCE
              |
              v
Keputusan tetap dibuat manusia
```

Posisi proyek harus dijelaskan secara jujur:

| Area | Status | Makna |
|---|---|---|
| Full-stack competition prototype | Siap | Upload, review, order entry, decision, recommendation, alternatives, dan technical trace berjalan. |
| Deterministic feasibility engine | Siap untuk prototype | CP-SAT melindungi existing due dates berdasarkan model kapasitas yang tersedia. |
| Alternative scenario engine | Siap untuk prototype | Later deadline, overtime, partial delivery, dan reassignment terbatas sudah disolve dan diranking. |
| Uncertainty-aware inference | Siap sebagai mekanisme | Interval, OOD, unseen category, comparable-history, dan authorization guardrail tersedia. |
| Model durasi produksi aktual | Belum tervalidasi | Artifact runtime lama berasal dari delapan baris simulasi dan tidak boleh mengotorisasi promise. |
| Tremblet benchmark AI | Advisory offline | Akurat untuk task benchmark plan-level yang terbatas, bukan job duration pabrik. |
| Factory pilot | Belum siap | Belum ada data partner, kalender resource nyata, ERP/MES integration, identity, atau tenant isolation. |
| Production deployment | Belum siap | Masih memerlukan validation, governance, security, monitoring, dan operational acceptance. |

Status teknis terakhir:

- `ADVISORY_ARCHITECTURE_READY` untuk arsitektur AI advisory Phase 6C;
- `OFFLINE_BENCHMARK_ONLY` untuk semua artifact Tremblet;
- tidak ada artifact ML yang diizinkan mengotorisasi customer promise secara otomatis;
- CP-SAT tetap menjadi feasibility authority dan manusia tetap menjadi decision authority.

## 2. Masalah yang diselesaikan

Sales sering perlu menjawab tanggal order sebelum mengetahui dampaknya terhadap kapasitas dan
pesanan yang sudah dijanjikan. Keputusan berdasarkan spreadsheet, intuisi, atau average duration
dapat menghasilkan dua kesalahan mahal:

1. menerima tanggal yang sebenarnya merusak existing commitments;
2. menolak order yang sebenarnya masih dapat dipenuhi melalui perubahan yang masuk akal.

BeforeYouPromise menggabungkan tiga jenis evidence:

- **operational data** untuk mengetahui pekerjaan dan kapasitas saat ini;
- **AI/analytics** untuk mengestimasi kebutuhan durasi beserta uncertainty;
- **operations research** untuk membuktikan apakah jadwal yang melindungi komitmen benar-benar ada.

Prinsip arsitekturnya:

> AI estimates. Solver verifies. Human decides.

## 3. Yang sudah selesai

### Phase 1 — data contract dan feasibility vertical slice

Selesai:

- canonical schema untuk order produksi;
- ingestion CSV dan XLSX;
- column normalization dan validation errors;
- immutable production-state representation;
- baseline deterministic scheduling example;
- API upload dan analyze-order.

Current production rows membutuhkan `order_id`, `product_family`, `quantity`, `workcenter`,
`processing_time`, `due_date`, dan `status`. Record aktif juga dapat memakai release, priority, dan
setup-family information.

### Phase 2 — processing-time model comparison

Selesai sebagai pipeline engineering:

- leakage analysis dan recorded split;
- mean dan median baselines;
- linear/ridge, random forest, dan histogram gradient boosting;
- MAE/RMSE comparison;
- persisted model, preprocessing, feature schema, dan reproducibility metadata.

Batas evidence: dataset yang digunakan hanya delapan baris simulasi. Hasilnya membuktikan pipeline
training dan inference, bukan akurasi industri.

### Phase 3 — uncertainty-aware inference

Selesai:

- point estimate, lower bound, upper bound, dan confidence label;
- unseen-category dan strong numeric OOD detection;
- insufficient comparable-history dan excessively-wide interval guardrail;
- low-confidence fallback dan authorization metadata.

Sistem tidak menyembunyikan uncertainty. Hasil `LOW_CONFIDENCE` memerlukan manual review.

### Phase 4 — protected CP-SAT feasibility

Selesai:

- active jobs dan incoming order dijadwalkan bersama;
- existing due dates diproteksi;
- release time, non-overlap, capacity, eligible resources, setup duration, dan overtime;
- completion time, tardiness, overtime, affected jobs, dan solver runtime;
- timeout/unknown tidak pernah disebut aman.

### Phase 5 — alternative promise scenarios

Jika tanggal awal tidak feasible, engine mengevaluasi:

1. later deadline;
2. overtime;
3. partial delivery;
4. resource reassignment hanya jika ada capability evidence pada input.

Setiap kandidat tetap disolve oleh CP-SAT. Ranking deterministik memprioritaskan existing
commitments, on-time quantity, tardiness, overtime, dan caller-supplied extra cost. Search masih
bounded dan satu lever per scenario; sistem belum mencari kombinasi overtime + partial delivery.

### Frontend integration

Approved UI/UX dipertahankan. Journey yang tersedia:

```text
Upload spreadsheet
  -> review current production
  -> enter incoming order
  -> Check Before Promising
  -> decision dan recommendation
  -> optional alternatives
  -> collapsed technical analysis
```

UI menangani loading, empty state, validation, API failure, empat decision states, dan HTML-safe
presentation. Stack trace dan raw backend error tidak ditampilkan ke pengguna bisnis.

### Phase 6A — public dataset qualification

Dua sumber dipisahkan berdasarkan semantic fitness, bukan sekadar jumlah baris.

**Kaggle furniture production timing**:

- 11.033-row “actual” file dan 33.989-row raw file diaudit;
- manufacturing relevance dan license memadai;
- target `Time`, unit, row grain, completion evidence, dan lineage antar-file tidak terdefinisi;
- hasil: `NOT_QUALIFIED` untuk model training.

Dataset ini tidak dibersihkan secara spekulatif karena cleaning tanpa semantic definition akan
menciptakan label yang tidak dapat dipertanggungjawabkan.

**Tremblet/Zenodo FJSP makespan benchmark**:

- peer-reviewed public benchmark;
- 22 CSV dan 220.019 plan-level rows;
- target dan row grain dapat diaudit;
- hasil: `QUALIFIED_WITH_SCOPE_LIMITATION` hanya untuk same-environment, plan-level,
  solver-found makespan estimation.

Tremblet tidak memenuhi kontrak untuk actual factory job-processing hours.

### Phase 6B — offline makespan benchmark

Eksperimen memakai sembilan primary setup-enabled environments dan split 70% train, 15%
calibration, dan 15% untouched final test per environment.

| Metric | Hasil |
|---|---:|
| Selected-model macro NMAE | 1,003% |
| Selected-model macro NRMSE | 1,264% |
| Best simple-baseline macro NMAE | 5,786% |
| Relative NMAE reduction | 82,67% |
| Nominal 90% empirical coverage | 89,22% |
| Conservative upper-bound coverage | 94,10% |
| Point-prediction under-rate | 49,82% |

Ridge terpilih pada 5/9 environments dan histogram gradient boosting pada 4/9. Satu predeclared
safety check gagal pada final test: minimum per-environment conservative coverage belum mencapai
93%. Keputusan Phase 6B adalah `DO_NOT_PROCEED` untuk runtime authority.

### Phase 6B.1 — safety-oriented uncertainty recovery

Metode terpilih adalah one-sided split-conformal 95% upper bound. Calibration-only diagnostic:

| Metric | Hasil |
|---|---:|
| Macro upper coverage | 94,96% |
| Minimum environment coverage | 94,67% |
| Normalized upper width | 2,097% |

Keputusan tetap `METHOD_PROMISING_BUT_NOT_CONFIRMATORY` karena tidak ada fresh blind holdout.
Calibration evidence tidak boleh dipakai sebagai confirmatory evidence.

### Phase 6C — advisory AI architecture

Tremblet ditempatkan pada boundary yang benar:

```text
Production state + incoming order
       |                         |
       v                         v
explicit environment       deterministic CP-SAT
adapter + makespan AI       feasibility authority
       |                         |
       v                         v
technical advisory          scenario + decision
       |                         |
       +------ decision trace ---+
                     |
                     v
                   human
```

Proteksi utama:

- output tetap `solver_found_plan_makespan` dalam `native_fjsp_time_unit`;
- tidak pernah ditulis ke `job_processing_hours` dan tidak dikonversi ke jam/hari;
- support states menolak unknown environment atau feature mismatch;
- model, preprocessing, metadata, calibration, dan registry diverifikasi dengan hash;
- arbitrary spreadsheet tidak dapat mengaktifkan Tremblet secara tersembunyi;
- model failure tidak menghentikan deterministic scheduling;
- AI tidak dapat mengubah decision state, ranking, atau scenario count.

`DO_NOT_PROCEED` pada Phase 6B dan `ADVISORY_ARCHITECTURE_READY` pada Phase 6C tidak bertentangan.
Yang pertama melarang model menjadi decision authority; yang kedua mengizinkan penggunaan terbatas
sebagai technical advisory yang tidak berwenang.

## 4. Kondisi data dan artifact

| Asset | Klasifikasi | Boleh digunakan untuk |
|---|---|---|
| `data/demo/production_jobs.csv` | Simulated demo | UI, API, dan solver demonstration. |
| `data/demo/historical_processing_times.csv` | Simulated demo, 8 rows | Pipeline demonstration saja. |
| Kaggle furniture timing | Public, semantics unresolved | Audit dan future requalification; bukan training. |
| Tremblet makespan | Public peer-reviewed benchmark | Offline plan-level same-environment experiments. |
| Processing-time artifact v1 | Simulated, not authorized | Demonstration dengan manual-review guardrail. |
| Tremblet Phase 6B/6B.1 artifacts | `OFFLINE_BENCHMARK_ONLY` | Advisory technical evidence pada compatible environment. |

Kalimat yang aman untuk lomba:

> Kami sudah membangun dan menguji arsitektur hybrid AI + constraint optimization secara end-to-end.
> Benchmark publik menunjukkan potensi model untuk estimasi makespan plan-level, sedangkan keputusan
> promise tetap diverifikasi oleh CP-SAT. Validasi pada data pabrik partner adalah gate berikutnya
> sebelum penggunaan operasional.

Kalimat yang tidak boleh digunakan:

- “Model sudah terbukti akurat untuk semua pabrik.”
- “AI otomatis memutuskan apakah order diterima.”
- “Coverage benchmark sama dengan false-safe rate bisnis.”
- “Tremblet memprediksi jam proses satu customer order.”
- “Sistem sudah production-ready.”

## 5. API dan verification

Endpoint utama:

- `GET /api/v1/health` — application health;
- `POST /api/v1/production-data` — upload dan validasi CSV/XLSX;
- `POST /api/v1/analyze-order` — prediction, CP-SAT, scenarios, ranking, dan trace;
- `GET /` — approved frontend;
- `GET /docs` — OpenAPI documentation.

Decision response berisi requested scenario, recommendation, alternatives, affected orders, solver
technical data, duration evidence, dan decision trace. Advisory AI hanya muncul di technical
metadata dan collapsed technical UI.

Final tree Phase 6C telah diverifikasi dengan:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --test frontend/tests/*.test.mjs
.\.venv\Scripts\python.exe -m ruff check ai\advisory backend\app tests\test_advisory_architecture.py
```

Hasil terakhir:

- 89 Python tests passed;
- 7 frontend tests passed;
- 12 focused Phase 6C tests passed;
- Ruff passed;
- 9/9 registered Tremblet environments lolos manifest/hash verification.

## 6. Kekurangan yang memblokir pilot

### P0 — evidence dan factory semantics

1. Belum ada historical actual-factory dataset dengan target duration yang terdefinisi.
2. Belum ada chronological unseen production period yang kredibel.
3. Belum ada authoritative unit, completion, downtime, rework, dan active/waiting definition.
4. Belum ada fresh blind confirmatory set untuk model atau uncertainty coverage.
5. Belum ada formal artifact approval untuk automatic customer commitment.

### P0 — scheduling fidelity

1. Kapasitas masih uniform per weekday, bukan resource calendar aktual.
2. Holiday, maintenance, downtime, shift break, dan shutdown belum dimodelkan.
3. Active job progress dan frozen operations belum tersedia.
4. Product-resource capability master belum tersedia.
5. Sequence-dependent setup matrix dan material availability belum tersedia.
6. Partial delivery belum memiliki minimum lot, packaging, atau commercial constraints.

### P0 — production platform

1. Dataset store dan latest-upload pointer masih process-local.
2. Belum ada durable database, tenant isolation, authentication, atau role authorization.
3. Belum ada immutable audit retention dan approval workflow.
4. Belum ada ERP/MES integration atau controlled write-back.
5. Belum ada secrets management, backup, disaster recovery, dan deployment hardening.
6. Belum ada production observability, alerting, data drift, dan calibration monitoring.

## 7. Roadmap menuju versi final

Roadmap dibagi berdasarkan evidence gate. Fase berikutnya tidak boleh dibuka hanya karena UI sudah
terlihat lengkap.

### Milestone A — competition-ready package

Tujuan: demo lomba stabil dan narasi dapat dipertanggungjawabkan, bukan production launch.

Pekerjaan:

1. publish source, docs, artifacts, dan provenance yang diperlukan ke repository resmi;
2. tetapkan data besar mana yang masuk Git, Git LFS, atau direproduksi lewat download script;
3. siapkan lima deterministic demo stories: safe, later date, overtime, partial, low confidence;
4. buat one-command demo start dan fallback port jika 8000 diblokir Windows;
5. lakukan live-demo rehearsal dan browser smoke test pada laptop presentasi;
6. siapkan architecture slide, metric caveats, dan 90-second product story;
7. simpan screenshot/video fallback tanpa mengubah hasil engine menjadi hard-coded.

Definition of done:

- clean clone dapat dijalankan dari README;
- seluruh automated tests lulus;
- lima demo cases repeatable;
- presenter dapat menjelaskan AI estimate, solver proof, dan human decision;
- tidak ada klaim actual-factory accuracy atau production readiness.

### Milestone B — Phase 7 decision backtesting

Tujuan: mengukur safety decision engine, bukan hanya model error.

1. Freeze business decision policy dan scenario bounds.
2. Susun backtest matrix untuk capacity, deadline, setup, overtime, partial, dan failure states.
3. Ukur false-safe, false-reject, commitment protection, recommendation stability, dan timeout rate.
4. Uji decision invariance ketika advisory AI tersedia/tidak tersedia.
5. Stress test job count, resource count, dan scenario count.
6. Dokumentasikan failure budget dan manual-review policy.

Tremblet tetap advisory. Fase ini tidak otomatis menaikkan authorization artifact.

### Milestone C — actual-factory data intake

Tujuan: memperoleh data yang sah untuk task produk sebenarnya.

Required contract minimal:

- stable order/operation ID;
- product/SKU/family dan quantity beserta unit;
- route dan eligible workcenter yang diketahui sebelum promise;
- order-created atau promise-decision timestamp;
- operation start, end, completion status, dan active/waiting definition;
- setup, downtime, rework, cancellation, dan correction semantics;
- resource calendar, shift, holiday, dan maintenance;
- target unit yang authoritative;
- provenance, extraction query, data owner, dan permitted use.

Data gate:

- row grain dan target semantics lulus review;
- leakage fields dikeluarkan;
- related operations tetap berada pada partition yang sama;
- split temporal dan final period tidak dipakai untuk selection;
- coverage diuji pada unseen period dan critical slices.

### Milestone D — shadow pilot

Tujuan: menjalankan sistem di samping proses manual tanpa mengirim promise otomatis.

1. Implement resource calendars, frozen work, progress, setup matrix, dan capability master.
2. Gunakan durable database dengan tenant, user, role, dan immutable audit log.
3. Integrasikan read-only ERP/MES data flow.
4. Retrain dan calibrate model pada qualified partner data.
5. Jalankan shadow decisions dan bandingkan dengan actual outcomes.
6. Buat planner override dengan reason code dan review dashboard.
7. Monitor drift, interval coverage, solver runtime, dan data-quality failures.

Definition of done:

- tidak ada automatic customer commitment;
- planner dapat mereproduksi alasan setiap recommendation;
- existing commitments tidak rusak pada acceptance suite;
- latency/reliability memenuhi target pilot yang disetujui partner;
- data dan model owner menandatangani evidence review.

### Milestone E — controlled operational release

Gate sebelum release:

1. Fresh blind confirmatory evaluation lulus predeclared thresholds.
2. End-to-end false-safe dan commitment-protection gates lulus.
3. Artifact authorization dinaikkan melalui governance review, bukan perubahan kode diam-diam.
4. Security, privacy, access, audit, backup, dan incident runbook lulus review.
5. ERP/MES write-back memakai human approval dan idempotency control.
6. Monitoring dan automatic fail-closed behavior diuji.
7. Rollback ke manual process telah direhearsal.

### Milestone F — production maturity

Setelah controlled release stabil:

- combined-lever scenario optimization;
- material/component constraints;
- resource-specific costs dan commercial rules;
- saved analyses dan approval queues;
- richer schedule visualization jika user research membutuhkannya;
- multi-site/tenant scale;
- retraining orchestration dan champion/challenger evaluation;
- customer communication integration setelah legal/business approval.

## 8. Urutan prioritas

```text
Repository + repeatable competition demo
                |
                v
Phase 7 decision backtesting and load tests
                |
                v
Qualified actual-factory data contract
                |
                v
Factory-specific scheduling fidelity
                |
                v
Shadow pilot and confirmatory evaluation
                |
                v
Governed artifact approval
                |
                v
Controlled operational release
```

Jangan menambah random public rows hanya agar dataset terlihat besar. Jumlah data tidak dapat
menggantikan definisi target, lineage, representativeness, dan prediction-time feature semantics.

## 9. Cara menjalankan demo lokal

Install:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Run pada port alternatif untuk menghindari `WinError 10013` di port default:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app `
  --host 127.0.0.1 `
  --port 8010 `
  --reload
```

Buka UI di `http://127.0.0.1:8010` dan OpenAPI di `http://127.0.0.1:8010/docs`. Gunakan
`data/demo/production_jobs.csv` dan selalu sebut sebagai simulated demo data.

## 10. Demo story untuk juri

1. **Problem:** sales perlu menjanjikan tanggal sebelum melihat dampaknya ke shop floor.
2. **Input:** upload current production dan masukkan incoming order.
3. **Uncertainty:** durasi tidak diperlakukan sebagai angka pasti.
4. **Verification:** CP-SAT mencari jadwal yang menjaga existing commitments.
5. **Action:** jika tanggal awal tidak aman, engine menyelesaikan dan meranking perubahan nyata.
6. **Trust:** plain-language reason dan technical trace tersedia, tetapi detail teknis collapsed.
7. **Boundary:** AI memberi estimate, solver memverifikasi, manusia memutuskan.
8. **Next step:** partner-data shadow pilot, bukan autonomous deployment.

## 11. Definition of “final”

| Level | Definisi |
|---|---|
| Competition final | Demo repeatable, tests hijau, story jelas, limitations terbuka. |
| Pilot final | Qualified factory data, factory constraints, durable platform, shadow validation. |
| Production final | Confirmatory gates, governance authorization, security/operations, controlled integration, monitoring, dan rollback. |

Saat ini proyek berada pada **working competition prototype**, mendekati competition-ready package,
tetapi belum pilot-ready dan belum production-ready.

## 12. Dokumen rujukan

- `README.md` — quick start dan repository overview;
- `docs/PROJECT_SUMMARY.md` — detail Phase 1–5 dan komponen awal;
- `docs/CANONICAL_SCHEMA.md` — upload data contract;
- `docs/GENERALITY_AUDIT.md` — audit penghapusan demo assumptions;
- `docs/PHASE6A_PUBLIC_DATASET_QUALIFICATION.md` — Kaggle rejection evidence;
- `docs/PHASE6A_TREMBLET_DATASET_QUALIFICATION.md` — Tremblet qualification scope;
- `docs/PHASE6B_MAKESPAN_BENCHMARK.md` — model comparison dan final-test evidence;
- `docs/PHASE6B1_SAFETY_CALIBRATION.md` — one-sided uncertainty recovery;
- `docs/PHASE6C_ADVISORY_AI_ARCHITECTURE.md` — current AI/solver authority boundary.

## 13. Keputusan berikutnya

Pekerjaan engineering berikutnya yang direkomendasikan adalah **competition packaging lalu Phase 7
decision backtesting**. Training model actual-factory harus tetap tertutup sampai dataset partner
lulus target, unit, timing, lineage, leakage, dan split contract.
