# BeforeYouPromise — Rangkuman Lengkap Proyek

> Status dokumen: kondisi repository per 17 Agustus 2026.
>
> Dokumen ini adalah ringkasan current-state utama. Dokumen fase lain tetap berguna untuk detail
> historis, tetapi implementasi runtime terbaru mengikuti arsitektur generik yang dijelaskan di sini.

## 1. Ringkasan eksekutif

BeforeYouPromise adalah decision-support system untuk manufaktur make-to-order. Tujuannya adalah
membantu planner menjawab satu pertanyaan sebelum memberikan janji kepada pelanggan:

> Apakah order baru dapat diselesaikan sesuai tanggal yang diminta tanpa merusak komitmen produksi
> yang sudah ada?

Sistem menerima spreadsheet kondisi produksi dan order pelanggan baru, memprediksi durasi produksi
beserta ketidakpastiannya, lalu memeriksa kelayakan jadwal menggunakan OR-Tools CP-SAT. Jika
permintaan asli tidak aman, sistem menghitung dan membandingkan alternatif seperti tanggal lebih
mundur, overtime, partial delivery, atau pemindahan ke workcenter lain yang memang didukung data.

Output akhirnya adalah salah satu dari:

- `SAFE_TO_PROMISE`;
- `PROMISE_WITH_CHANGES`;
- `DONT_PROMISE_THIS_DATE`;
- `LOW_CONFIDENCE`.

Semua keputusan dilengkapi alasan faktual dan decision trace. Tidak ada order ID, produk, mesin,
tanggal, kuantitas rekomendasi, prediksi, hasil solver, atau keputusan demo yang di-hard-code di
runtime.

## 2. Apa yang sudah tersedia

| Area | Status | Implementasi yang tersedia |
|---|---|---|
| Frontend | Selesai untuk MVP | UI tiga layar yang sudah disetujui, responsive, accessible, dan terhubung ke API |
| Backend API | Selesai untuk MVP | FastAPI, upload data, analisis order, error contract, static frontend serving |
| Data ingestion | Selesai | CSV/XLSX, alias kolom, custom mapping, normalization, validation |
| Production state | Selesai | Immutable jobs/workcenters/load dari data upload aktual |
| ML baseline | Selesai secara teknis | Mean, median, linear, Ridge, random forest, histogram gradient boosting |
| Model selection | Selesai secara teknis | Chronological holdout, MAE/RMSE, artefak dan metadata reproducibility |
| Uncertainty | Selesai secara teknis | Interval empiris, confidence label, OOD/comparability guardrails |
| Scheduling | Selesai untuk scope MVP | OR-Tools CP-SAT, due date, release, capacity, resource, setup, overtime |
| Alternatives | Selesai untuk scope MVP | Later date, overtime, partial delivery, resource reassignment |
| Ranking | Selesai | Ranking lexicographic berbasis hasil solver dan business priorities |
| Decision trace | Selesai | Data version, model version, prediction, uncertainty, solver, rank, final decision |
| Testing | Selesai dan hijau | 54 Python tests, 7 JavaScript tests, browser smoke test |
| Production readiness | Belum | Model masih memakai delapan data simulasi dan belum diotorisasi untuk automatic promise |

## 3. Arsitektur sistem

```text
┌──────────────────────────────────────────────────────────────────────┐
│ Frontend: HTML + CSS + browser-native JavaScript                     │
│ Upload → review production → order form → decision/recommendation    │
└───────────────────────────────┬──────────────────────────────────────┘
                                │ same-origin HTTP
┌───────────────────────────────▼──────────────────────────────────────┐
│ Backend: FastAPI                                                    │
│ API validation, dataset store, orchestration, safe error handling   │
└───────────────┬───────────────────────┬───────────────────────┬──────┘
                │                       │                       │
┌───────────────▼────────────┐ ┌────────▼──────────────┐ ┌──────▼─────────────┐
│ AI                         │ │ Optimizer             │ │ Decision           │
│ ingestion, features,       │ │ production state,     │ │ scenarios, ranking,│
│ model, uncertainty, OOD    │ │ calendar, CP-SAT      │ │ final policy       │
└────────────────────────────┘ └───────────────────────┘ └────────────────────┘
```

Pemisahan tanggung jawab saat ini:

- `data/`: template, sample input, dan canonical data yang diproses;
- `ai/`: ingestion, feature contract, training, inference, uncertainty;
- `optimizer/`: production-state representation dan scheduling CP-SAT;
- `decision/`: domain contracts, scenario generation, ranking, final decision policy;
- `backend/`: API dan orchestration;
- `frontend/`: presentation saja, tanpa business decision logic;
- `tests/`: deterministic fixtures, integration tests, dan property expectations;
- `docs/`: dokumentasi arsitektur dan metodologi.

Package `decision/` tidak bergantung pada package backend. Backend mengimpor domain contracts dan
mengorkestrasi komponen, bukan menentukan rekomendasi berdasarkan data presentasi.

## 4. Runtime flow yang berlaku

```text
CSV/XLSX bytes
  → generic ingestion dan optional column mapping
  → canonical normalization
  → validation
  → content-addressed dataset storage
  → production state dari current jobs
  → incoming-order validation
  → feature generation per eligible workcenter
  → persisted ML model prediction
  → uncertainty interval
  → confidence, OOD, dan comparable-history checks
  → ceil(interval upper bound) sebagai conservative duration
  → baseline CP-SAT untuk existing commitments
  → CP-SAT untuk exact requested scenario
       ├─ feasible + authorized → SAFE_TO_PROMISE
       ├─ feasible + weak/unapproved evidence → LOW_CONFIDENCE
       └─ infeasible
            → generate configured alternatives
            → predict ulang untuk quantity/resource yang berubah
            → solve setiap kandidat yang dihasilkan
            → hanya kandidat feasible dan protected yang diranking
            → pilih hasil terbaik
                 ├─ authorized → PROMISE_WITH_CHANGES
                 ├─ weak/unapproved evidence → LOW_CONFIDENCE
                 └─ tidak ada kandidat feasible → DONT_PROMISE_THIS_DATE
  → plain-language reason + complete decision trace
```

Incoming order tidak menerima manual `processing_time`. Field asing tersebut ditolak oleh API agar
semua analisis selalu melewati model dan uncertainty layer. `processing_time` tetap wajib untuk
current jobs karena nilainya mewakili remaining work yang benar-benar sedang berada di shop floor.

## 5. Repository map

```text
PROMISE/
├── ai/
│   ├── artifacts/processing_time_v1/
│   ├── features/
│   ├── inference/
│   ├── preprocessing/
│   └── training/
├── backend/app/
│   ├── api/
│   ├── config/
│   ├── schemas/
│   └── services/
├── data/
│   ├── demo/
│   ├── processed/
│   └── templates/
├── decision/
│   ├── contracts.py
│   ├── policy.py
│   └── scenarios.py
├── docs/
├── frontend/
│   ├── js/
│   └── tests/
├── optimizer/
├── scripts/
├── tests/
├── Dockerfile
├── docker-compose.yml
├── pyproject.toml
└── README.md
```

File inti:

| File | Fungsi |
|---|---|
| `ai/preprocessing/ingestion.py` | Membaca CSV/XLSX, mapping, normalization, validation |
| `ai/preprocessing/schema.py` | Canonical production record dan status semantics |
| `ai/features/processing_time.py` | Feature contract dan leakage analysis |
| `ai/training/model_comparison.py` | Split, preprocessing, candidate evaluation, persistence |
| `ai/training/uncertainty.py` | Leave-one-out residual calibration dan guardrail metadata |
| `ai/inference/processing_time.py` | Point prediction, interval, confidence, OOD checks |
| `optimizer/capacity.py` | `ProductionState`, `ProductionJob`, dan work-calendar utilities |
| `optimizer/production_optimizer.py` | General OR-Tools CP-SAT formulation |
| `decision/scenarios.py` | Alternative generation, solver invocation, ranking |
| `decision/policy.py` | Generic final status dan decision explanation policy |
| `decision/contracts.py` | Transport-independent request/scenario contracts |
| `backend/app/services/analysis.py` | End-to-end orchestration dan decision trace |
| `backend/app/services/dataset_store.py` | Local content-addressed canonical dataset store |
| `backend/app/api/routes.py` | Versioned API endpoints |
| `frontend/js/app.js` | Screen state dan interaction flow |
| `frontend/js/presentation.js` | Manufacturing-language view mapping |

## 6. Canonical operational data

Upload mendukung `.csv` dan `.xlsx`. Legacy `.xls` belum didukung.

| Field | Required | Tipe/aturan |
|---|---:|---|
| `order_id` | Ya | Text, non-empty, unik |
| `product_family` | Ya | Text, non-empty |
| `quantity` | Ya | Number lebih dari nol |
| `due_date` | Ya | Tanggal valid, tidak sebelum `release_date` |
| `workcenter` | Ya | Text, fixed workcenter untuk current job |
| `status` | Ya | `active`, `queued`, `released`, `pending`, `completed`, `cancelled` |
| `processing_time` | Kondisional | Remaining production hours; wajib dan positif untuk current job |
| `release_date` | Tidak | Default ke planning date ketika kosong |
| `setup_family` | Tidak | Digunakan untuk setup-transition check jika setup hours diberikan |
| `priority` | Tidak | Integer positif, default `1` |

Status yang memakai current capacity adalah `active`, `queued`, `released`, dan `pending`.
`completed` dan `cancelled` tidak ikut current scheduling.

Mapping layer sudah mengenali canonical English headings dan beberapa alias umum, termasuk:

- `Jumlah` → `quantity`;
- `Tanggal Selesai` → `due_date`;
- `Mesin` → `workcenter`.

Perusahaan dengan nama kolom berbeda dapat mengirim JSON `column_mapping` saat upload. Kolom ekstra
dilaporkan sebagai `ignored_columns`, bukan diam-diam dipakai untuk decision logic.

Dataset yang lolos disimpan sebagai canonical CSV. ID dataset adalah 16 karakter awal SHA-256 dari
isi canonical, sedangkan `active_dataset.txt` menunjuk upload aktif terakhir. Karena content-
addressed, isi canonical yang sama mendapatkan ID yang sama.

Template tersedia di `data/templates/production_orders_template.csv`.

## 7. Data yang tersedia sekarang

### 7.1 Current production sample

`data/demo/production_jobs.csv` berisi tiga current jobs:

- dua job product family A di M1;
- satu job product family B di M2;
- total tiga status `active`/`queued` dengan remaining processing time.

File ini hanya sample input untuk menjalankan engine.

### 7.2 Historical processing-time sample

`data/demo/historical_processing_times.csv` berisi delapan completed jobs:

- empat kombinasi A/M1;
- empat kombinasi B/M2;
- quantity 280–520;
- target `processing_time` 6–13 jam;
- empat release-date groups.

Data ini berklasifikasi `SIMULATED_DEMO`. Ia cukup untuk membuktikan pipeline training/inference,
tetapi sama sekali belum cukup untuk membuktikan akurasi industri.

### 7.3 Data yang belum tersedia

- histori produksi nyata dalam skala representatif;
- resource capability master;
- kalender per mesin, shift, holiday, maintenance, dan downtime;
- setup matrix dan initial machine setup;
- progress/WIP percentage atau frozen schedule;
- minimum lot, packaging, dan aturan split order;
- biaya overtime/resource yang berasal dari ERP;
- data supplier/material availability;
- data kualitas, breakdown, scrap, dan rework.

## 8. Machine-learning baseline

### 8.1 Target dan features

Target: `processing_time` dalam production hours.

Features yang digunakan:

- numeric: `quantity`;
- categorical: `product_family`, `workcenter`.

Field yang dikeluarkan dari features:

- `order_id`: identifier dan memorization risk;
- `processing_time`: target leakage langsung;
- `release_date`: temporal split key;
- `due_date`: commercial/planning commitment;
- `status`: eligibility field;
- `setup_family` dan `priority`: belum masuk baseline feature contract.

Leakage analysis dijalankan sebelum training. Training berhenti jika selected features mengandung
target atau jika ditemukan future-outcome columns yang tidak aman.

### 8.2 Split strategy

- chronological holdout berdasarkan `release_date`;
- tanpa shuffle;
- seluruh row dengan release date sama tetap dalam group yang sama;
- enam training rows;
- dua holdout rows;
- training berakhir pada 2026-07-22;
- holdout dimulai pada 2026-07-29.

Holdout dipakai untuk memilih model, sehingga belum ada untouched final test set.

### 8.3 Preprocessing

- numeric missing values: training median;
- numeric scaling: `StandardScaler`;
- categorical encoding: dense one-hot;
- unknown category: encoded as all-zero category;
- preprocessing saat comparison hanya fit pada training rows;
- selected estimator dan preprocessing kemudian direfit pada semua eligible rows.

### 8.4 Model comparison result

| Model | MAE | RMSE |
|---|---:|---:|
| Linear regression | **0.657895** | **0.694881** |
| Ridge | 1.031540 | 1.032207 |
| Histogram gradient boosting | 1.250050 | 1.274816 |
| Random forest | 1.380000 | 1.384377 |
| Global mean | 2.000000 | 2.828427 |
| Global median | 2.000000 | 2.828427 |

Selection policy: lowest holdout MAE, kemudian RMSE, lalu documented simplicity order untuk exact
tie. Model yang terpilih adalah `linear_regression`, version
`linear_regression:a2ae4cc7e0c2`.

XGBoost terpasang tetapi tidak digunakan karena delapan rows tidak cukup untuk membenarkan
kompleksitas tambahan. CatBoost tidak terpasang dan juga tidak justified untuk dataset ini.

### 8.5 Persisted artifacts

Folder `ai/artifacts/processing_time_v1/` berisi:

- `model_comparison.csv`;
- `best_model.joblib`;
- `preprocessing.joblib`;
- `inference_pipeline.joblib`;
- `feature_schema.json`;
- `leakage_analysis.json`;
- `reproducibility_metadata.json`;
- `uncertainty_calibration.json`.

Metadata menyimpan hash dataset, split, seed, hyperparameters, software versions, source commit,
dirty-worktree state, limitations, model version, dan decision authorization policy.

## 9. Uncertainty-aware inference

Interval menggunakan empirical leave-one-out absolute residual method:

1. setiap historical row di-hold-out satu kali;
2. model dan preprocessing fresh difit pada tujuh row lain;
3. absolute residual untuk holdout dicatat;
4. finite-sample residual quantile menjadi symmetric interval radius;
5. lower bound dibatasi minimum nol.

Konfigurasi saat ini:

- nominal coverage: 80%;
- calibration rows: 8;
- global interval radius: sekitar 0.7805 jam;
- exact comparable group minimum: 4 rows;
- maximum relative interval width: 50%;
- strong numeric OOD: three-IQR outer fence;
- `HIGH` confidence minimum: 30 calibration rows dan 10 exact comparable rows.

Akibatnya, sample saat ini hanya dapat menghasilkan `MEDIUM` pada input yang bersih, bukan `HIGH`.

`LOW` confidence dipaksakan jika:

- product/workcenter category belum pernah terlihat;
- quantity strongly out-of-distribution;
- exact product-family/workcenter comparables kurang dari empat;
- uncertainty interval terlalu lebar;
- raw point prediction tidak positif.

Model output tidak disembunyikan ketika confidence rendah. Response tetap menampilkan point
prediction, lower bound, upper bound, nominal coverage, warnings, guardrail reasons, dan upper-bound
fallback. Namun keputusan memerlukan manual review.

Runtime juga memeriksa `decision_policy` pada model metadata dan calibration metadata. Keduanya
harus memberi otorisasi agar model dapat mendukung automatic promise. Missing atau denied policy
selalu fail-closed.

Artefak sample saat ini memiliki:

```text
automatic_commitment_allowed = false
```

Artinya hasil capacity-feasible dari model bawaan tetap berstatus `LOW_CONFIDENCE`, bukan automatic
approval. Test suite memakai salinan temporary yang diotorisasi khusus test agar seluruh decision
state dapat diuji tanpa mengubah policy artefak bawaan.

## 10. Production-state representation

`ProductionState` dibangun dari upload aktual dan berisi:

- `planning_date`;
- active jobs;
- workcenter states;
- active order IDs per workcenter;
- total remaining processing hours per workcenter;
- configured daily capacity.

Setiap `ProductionJob` menyimpan order ID, product family, quantity, due date, workcenter, remaining
hours, release date, priority, setup family, incoming flag, eligible resources, dan optional
resource-specific duration.

Nilai workcenter, job, product family, due date, dan remaining load tidak diasumsikan oleh engine;
semuanya berasal dari uploaded data atau incoming request. Daily capacity berasal dari environment
configuration.

## 11. CP-SAT production optimization

Runtime utama memakai `ProductionFeasibilityOptimizer` berbasis OR-Tools CP-SAT.

### 11.1 Constraints

- processing duration per eligible workcenter;
- release time;
- hard due dates untuk existing commitments;
- elastic incoming due date untuk menghitung earliest protected completion dan tardiness;
- exactly-one resource assignment untuk incoming job;
- optional intervals dan `NoOverlap` per workcenter;
- sequence circuit per workcenter;
- setup-transition precedence ketika setup family berubah;
- configured setup time;
- regular weekday capacity;
- optional weekday overtime;
- protected baseline schedule untuk mendeteksi affected jobs.

Existing jobs tetap mempunyai fixed uploaded workcenter. Incoming order dapat menggunakan alternate
workcenters hanya jika disebutkan di `eligible_workcenters` dan workcenter tersebut benar-benar ada
di uploaded production data.

### 11.2 Time model

- satu integer slot = satu production hour;
- weekend memiliki zero production capacity;
- workday dimulai pukul 08:00 secara default;
- regular capacity default delapan jam per weekday;
- overtime memperpanjang shift weekday;
- job bersifat non-preemptive;
- holiday, breaks, dan machine-specific calendars belum dimodelkan.

### 11.3 Safety hierarchy dan objective

Existing commitments disolve lebih dulu. Jika baseline existing jobs sendiri tidak feasible, order
baru tidak boleh dinyatakan aman.

Objective menggunakan bounded lexicographic hierarchy:

1. minimize incoming tardiness;
2. minimize scheduled overtime;
3. minimize weighted completion.

Existing due dates tetap hard constraints. Solver timeout atau status `UNKNOWN` tanpa incumbent tidak
pernah dianggap aman.

### 11.4 Solver result

Hasil mencakup:

- feasible/infeasible;
- solver status;
- schedule availability;
- assigned resource;
- completion time;
- affected job IDs;
- incoming tardiness hours;
- overtime hours;
- objective value;
- best objective bound;
- diagnostic;
- runtime.

## 12. Alternative scenario generation

Alternatif hanya dibuat setelah exact customer request terbukti capacity-infeasible. Masing-masing
kandidat tetap melewati prediksi yang relevan dan CP-SAT yang sama.

### 12.1 Later deadline

- memajukan due date satu calendar day per iterasi;
- default search horizon 30 hari;
- configurable 1–90 hari;
- mengembalikan earliest protected feasible deadline.

### 12.2 Overtime

- menguji integer overtime levels;
- default cap dua jam per weekday;
- mencari level terkecil yang menghasilkan full on-time protected schedule;
- extra cost dihitung hanya dari caller-provided cost.

### 12.3 Partial delivery

- default candidate fractions: 75%, 50%, 25%;
- list harus unik, descending, dan berada antara nol dan satu;
- semua configured fractions dievaluasi;
- first quantity dan remainder diprediksi secara terpisah;
- first delivery harus feasible pada requested date;
- remainder dijadwalkan pada earliest protected completion;
- tidak ada hard-coded 350/150 atau split output tertentu.

### 12.4 Resource reassignment

- hanya dievaluasi jika caller memberi `eligible_workcenters`;
- kandidat harus muncul di uploaded production data;
- duration diprediksi ulang untuk setiap alternative workcenter;
- engine tidak menebak capability hanya dari nama mesin atau histori kebetulan.

### 12.5 Batas search

Setiap candidate family mengubah satu lever pada satu waktu. Kombinasi seperti overtime + later date
atau overtime + resource reassignment belum dicari.

## 13. Scenario ranking

Hanya kandidat feasible yang tetap melindungi existing commitments yang menerima rank.

Urutan ranking:

1. protect every existing commitment;
2. maximize fraction quantity yang selesai pada original due date;
3. minimize customer-relative tardiness untuk full completion;
4. minimize scheduled overtime;
5. minimize configured incremental cost;
6. deterministic tie-break berdasarkan scenario type dan scenario ID.

Tidak ada rule bahwa partial delivery, overtime, later date, atau resource reassignment selalu lebih
baik. Rank sepenuhnya bergantung pada hasil solver dan configured costs.

Cost fields yang tersedia:

- `overtime_cost_per_hour`;
- `partial_delivery_fixed_cost`;
- `resource_reassignment_fixed_cost`;
- `resource_reassignment_cost_by_workcenter`.

Semua default ke nol. Currency/cost unit ditentukan caller karena repository belum memiliki ERP
cost master.

## 14. Decision semantics

| Status | Arti |
|---|---|
| `SAFE_TO_PROMISE` | Exact requested scenario feasible, existing commitments protected, evidence authorized |
| `PROMISE_WITH_CHANGES` | Exact request unsafe, tetapi top-ranked alternative feasible, protected, dan authorized |
| `DONT_PROMISE_THIS_DATE` | Exact request dan seluruh bounded alternatives tidak menghasilkan acceptable protected schedule |
| `LOW_CONFIDENCE` | Capacity-feasible requested/recommended scenario memakai evidence yang lemah atau belum diotorisasi |

Explanation dibangun dari hasil aktual: conservative duration, capacity, assigned workcenter,
completion time, affected jobs, tardiness, overtime, scenario rank, dan configured changes.

## 15. Decision trace

Setiap `POST /api/v1/analyze-order` menghasilkan trace yang mencakup:

- random 32-character `request_id`;
- `input_data_version` berupa dataset ID;
- model versions;
- seluruh relevant predictions beserta quantity input;
- point, lower, upper, confidence, dan conservative duration;
- conservative policy `CEIL_INTERVAL_UPPER_BOUND_HOURS`;
- requested-scenario solver result;
- generated scenario IDs;
- solver status/runtime untuk semua scenario;
- predictions untuk changed quantity/resource;
- ranking result;
- final decision.

Trace ini adalah bukti bahwa output berasal dari model, uncertainty layer, solver, dan ranking yang
benar-benar dijalankan.

## 16. Backend API

Base path: `/api/v1`.

### 16.1 Health

```http
GET /api/v1/health
```

Response:

```json
{"status": "ok", "service": "before-you-promise"}
```

### 16.2 Upload production data

```http
POST /api/v1/production-data
Content-Type: multipart/form-data
```

Inputs:

- `file`: CSV atau XLSX, maksimal 10 MB secara default;
- `column_mapping`: optional JSON object.

Response HTTP 201 berisi:

- dataset ID;
- filename;
- row count;
- active order count;
- known workcenters;
- known product families;
- applied mapping;
- ignored columns;
- canonical column list.

### 16.3 Analyze incoming order

```http
POST /api/v1/analyze-order
Content-Type: application/json
```

Core request:

```json
{
  "dataset_id": "optional-16-char-id",
  "order_id": "CUSTOMER-ORDER-001",
  "product_family": "A",
  "quantity": 500,
  "requested_due_date": "2026-08-18",
  "workcenter": "M1",
  "eligible_workcenters": [],
  "release_date": "2026-08-17",
  "planning_date": "2026-08-17",
  "priority": 1,
  "setup_family": "A",
  "setup_time_hours": 0,
  "overtime_hours_per_day": 0
}
```

`dataset_id` boleh dihilangkan untuk memakai latest active upload. Unknown request fields ditolak;
manual incoming processing duration tidak tersedia.

Optional scenario policy:

```json
{
  "scenario_policy": {
    "max_deadline_extension_days": 30,
    "max_overtime_hours_per_day": 2,
    "partial_delivery_fractions": [0.75, 0.5, 0.25],
    "overtime_cost_per_hour": 50,
    "partial_delivery_fixed_cost": 75,
    "resource_reassignment_fixed_cost": 25,
    "resource_reassignment_cost_by_workcenter": {
      "M2": 20
    }
  }
}
```

Response utama berisi:

- status dan feasibility;
- plain-language summary;
- exact requested scenario;
- recommended scenario;
- seluruh evaluated scenarios;
- skipped-scenario reasons;
- ranking policy;
- affected orders;
- technical solver metrics;
- complete decision trace.

### 16.4 Error contract

Frontend tidak menerima raw traceback. Error code yang tersedia mencakup:

- `INVALID_PRODUCTION_DATA` — spreadsheet/mapping/row validation gagal;
- `INVALID_REQUEST` — incoming request field tidak valid;
- `DATASET_NOT_LOADED` — belum ada dataset aktif atau ID tidak ditemukan;
- `FILE_TOO_LARGE` — upload melewati batas;
- `HTTP_ERROR` — HTTP error generik;
- `INTERNAL_ERROR` — unexpected error, tanpa stack trace ke user.

## 17. Frontend

Frontend tidak menggunakan React/Vue/Angular. Stack-nya adalah semantic HTML, design-token CSS,
dan browser-native JavaScript yang diserve oleh process FastAPI yang sama.

UI/UX existing tetap dipertahankan. User journey:

```text
Upload spreadsheet
→ review current production
→ enter incoming customer order
→ Check Before Promising
→ view decision
→ view recommended scenario
→ optionally compare alternatives
→ optionally open technical analysis
```

Screen utama:

1. overview/upload;
2. incoming-order request form;
3. decision-first result.

State yang ditangani:

- loading upload dan analysis;
- inline form validation;
- invalid spreadsheet;
- network/timeout/API failure;
- stale dataset;
- empty state;
- safe;
- promise with changes;
- do not promise;
- low confidence.

Technical details dan alternative comparison collapsed secara default. UI tidak memperlihatkan raw
enum names, stack traces, model artifact names, atau solver jargon sebagai pesan utama.

Decision language:

- Safe: “This order is safe to promise.”
- Changes: “You can take this order — but not exactly as requested.”
- Don't: “Don't promise this date.”
- Low confidence: “Review this result before making a promise.”

Accessibility/responsive support:

- native form controls dan disclosures;
- skip link;
- visible keyboard focus;
- polite live region;
- mobile single-column layout;
- reduced-motion support;
- HTML escaping untuk API-controlled presentation text.

Browser local storage hanya menyimpan summary upload aktif. Approval action belum menulis kembali ke
backend atau ERP.

## 18. Configuration

| Environment variable | Default | Fungsi |
|---|---|---|
| `BYP_DATA_DIR` | `data/processed` | Local canonical dataset store |
| `BYP_MODEL_ARTIFACT_DIR` | `ai/artifacts/processing_time_v1` | Model/calibration artifact folder |
| `BYP_DAILY_CAPACITY_HOURS` | `8` | Uniform regular hours per weekday |
| `BYP_WORKDAY_START_HOUR` | `8` | Local shift start hour |
| `BYP_SOLVER_TIMEOUT_SECONDS` | `5` | CP-SAT timeout per solve |
| `BYP_SOLVER_RANDOM_SEED` | `42` | Reproducible solver seed |
| `BYP_MAXIMUM_UPLOAD_BYTES` | `10485760` | Maximum upload bytes |
| `BYP_TIMEZONE` | `Asia/Jakarta` | Runtime planning timezone |

Configuration divalidasi saat startup. Capacity harus positif, regular day tidak boleh melewati
midnight, solver timeout harus positif, dan timezone harus valid.

## 19. Cara menjalankan

### 19.1 Local Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

Buka:

- UI: `http://127.0.0.1:8000`;
- OpenAPI: `http://127.0.0.1:8000/docs`;
- health: `http://127.0.0.1:8000/api/v1/health`.

Jika muncul `WinError 10013`, gunakan port lain:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8001
```

Lalu buka `http://127.0.0.1:8001`.

### 19.2 Docker

```powershell
docker compose up --build
```

Container expose port 8000 dan mount `data/processed` agar uploaded canonical datasets tetap ada di
host.

## 20. Training dan inference commands

Menjalankan model comparison sample:

```powershell
.\.venv\Scripts\python.exe -m ai.training.run
```

Mengkalibrasi uncertainty:

```powershell
.\.venv\Scripts\python.exe -m ai.training.uncertainty_run
```

Menjalankan offline inference:

```powershell
.\.venv\Scripts\python.exe -m ai.inference.run --quantity 480 --product-family A --workcenter M1
```

Jangan memakai `--authorize-automatic-commitment` untuk sample data. Flag tersebut hanya layak
dipakai setelah dataset nyata, evaluation, review, dan governance approval memadai; model dan
calibration harus sama-sama diotorisasi.

## 21. Testing dan verification

Commands:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
node --test frontend/tests/*.test.mjs
.\.venv\Scripts\python.exe -m compileall -q ai backend decision optimizer scripts
.\.venv\Scripts\python.exe scripts\frontend_browser_smoke.py
git diff --check
```

Hasil verifikasi terakhir:

- 54 Python tests passed;
- 7 JavaScript tests passed;
- browser smoke journey passed;
- Python compile check passed;
- diff hygiene passed.

Coverage perilaku mencakup:

- CSV dan XLSX ingestion;
- Indonesian aliases dan explicit mapping;
- human-readable validation;
- production-state construction;
- safe dan overloaded schedule;
- existing commitment protection;
- setup transition;
- overtime;
- resource assignment;
- deterministic scheduling;
- leakage-safe split dan all-model comparison;
- persisted artifacts;
- uncertainty interval dan seluruh low-confidence guardrails;
- safe/later/partial/overtime/resource alternatives;
- deterministic ranking;
- no feasible alternative;
- artifact authorization;
- decision trace;
- rejection of manual duration bypass;
- capacity/commitment monotonicity properties;
- frontend state mapping dan HTML escaping.

## 22. Generality proof

Same endpoint dan pipeline telah diuji pada lima unrelated input conditions:

| Case | Input condition | Result |
|---|---|---|
| A | Order naturally fits | `SAFE_TO_PROMISE` |
| B | Original date unsafe, later date feasible | Later-date recommendation |
| C | Partial delivery lebih dekat ke customer request | Partial-delivery recommendation |
| D | Overtime mempertahankan full on-time delivery | Overtime recommendation |
| E | Product/workcenter combination tanpa comparable history | `LOW_CONFIDENCE` |

Property expectations yang sudah diuji:

- capacity yang turun tidak membuat infeasible schedule menjadi feasible;
- menambah existing commitment tidak menciptakan capacity;
- quantity yang lebih besar memicu inference baru dan upper duration yang lebih besar untuk baseline
  model saat ini;
- strongly OOD input tidak mempertahankan confidence palsu;
- semua configured partial splits mendapatkan prediksi dan solve masing-masing.

## 23. Hal yang belum tersedia

### 23.1 P0 — wajib sebelum klaim produksi

1. Dataset historis nyata dan lebih besar dari partner/manufacturer.
2. Data-quality assessment, missingness policy, dan representativeness analysis.
3. Retraining dan evaluation dengan train/validation/test temporal yang kredibel.
4. Calibration coverage validation pada unseen production period.
5. Formal model/artifact approval sebelum automatic promise diaktifkan.
6. Machine-specific capacity calendars, downtime, holiday, dan maintenance.
7. Capability master untuk product-to-resource eligibility.
8. Frozen jobs/current progress agar active execution tidak bebas diresequence.

### 23.2 P1 — penting untuk pilot

1. Database dan tenant isolation; latest-upload pointer saat ini process-global.
2. Authentication, authorization, dan audit retention.
3. ERP/MES/WMS integration dan production write-back.
4. Initial machine setup dan sequence-dependent setup matrix.
5. Material/component availability constraints.
6. Partial-delivery lot, packaging, dan commercial constraints.
7. Combined-lever scenario search.
8. Real cost model untuk overtime, resource move, dan split delivery.
9. Performance/load testing untuk job dan scenario count besar.
10. Monitoring, model drift, calibration drift, dan retraining workflow.

### 23.3 P2 — product maturity

1. User/role management.
2. Saved analyses dan approval workflow.
3. Scenario comparison export/PDF.
4. Notification/customer communication integration.
5. Multi-language content.
6. Rich Gantt/production schedule visualization jika benar-benar dibutuhkan user.

## 24. Risiko teknis dan interpretasi

- Delapan sample rows dapat menghasilkan metric yang terlihat bagus tetapi sangat tidak stabil.
- Product family dan workcenter sangat berkorelasi pada sample; generalisasi antar-mesin belum
  terbukti.
- Holdout dipakai untuk model selection dan tidak ada final untouched test set.
- Nominal 80% interval bukan formal production coverage guarantee.
- Uniform weekday capacity terlalu sederhana untuk factory calendar nyata.
- Solver search bersifat bounded; `DONT_PROMISE_THIS_DATE` berarti tidak feasible dalam model dan
  configured search bounds, bukan bukti matematis untuk seluruh kemungkinan operasional dunia nyata.
- Costs default nol dan tidak boleh ditafsirkan sebagai biaya aktual.
- Presence workcenter di upload membuktikan identitas resource, bukan capability untuk semua produk.
- Process-local dataset storage belum cocok untuk multi-user production deployment.
- Browser approval saat ini hanya UI-side note, bukan ERP commitment transaction.

## 25. Posisi proyek untuk lomba

Kekuatan yang sudah nyata:

- problem statement dekat dengan kebutuhan manufaktur;
- end-to-end vertical slice benar-benar berjalan;
- hybrid AI + operations research, bukan sekadar chatbot;
- uncertainty tidak disembunyikan;
- existing commitments diproteksi sebagai hard constraints;
- recommendation berasal dari solved alternatives;
- decision trace memperkuat explainability dan auditability;
- UI sederhana untuk non-technical manufacturing user;
- demo result tidak di-hard-code.

Hal yang tidak boleh di-overclaim:

- model belum terbukti akurat pada data industri;
- sample artifact belum production-approved;
- sistem belum terintegrasi dengan ERP/MES;
- belum ada multi-tenant security maupun production MLOps;
- belum ada bukti performa pada factory-scale workloads.

Narasi kompetisi yang aman:

> BeforeYouPromise adalah working, traceable decision-engine prototype yang membuktikan bagaimana
> historical duration prediction, explicit uncertainty, dan constraint optimization dapat
> digabungkan untuk melindungi existing commitments sebelum menerima order baru. Tahap berikutnya
> adalah validasi dengan data industri dan integration pilot.

## 26. Rekomendasi pekerjaan berikutnya

Urutan yang paling bernilai:

1. Dapatkan dan audit dataset nyata.
2. Definisikan data contract untuk machine calendar, eligibility, progress, setup, dan downtime.
3. Retrain/evaluate/calibrate pada chronological production periods yang cukup.
4. Baru berikan authorization metadata kepada artifact yang lolos review.
5. Buat lima demo inputs dari engine nyata: safe, later, partial, overtime, low confidence.
6. Tambahkan performance benchmark dan operational acceptance tests.
7. Siapkan competition story, system diagram, metrics caveat, dan live-demo fallback.

Jangan menambah banyak data acak hanya demi volume. Data besar yang tidak representatif dapat
memperburuk model dan membuat metric menyesatkan. Prioritaskan lineage, schema compatibility,
target definition, temporal ordering, dan variasi produk/workcenter yang benar.

## 27. Dokumentasi terkait

- `README.md` — quick start dan project overview;
- `docs/CANONICAL_SCHEMA.md` — canonical upload schema;
- `docs/PHASE2_MODELING.md` — model comparison methodology;
- `docs/PHASE3_UNCERTAINTY.md` — interval dan confidence guardrails;
- `docs/PHASE4_PRODUCTION_OPTIMIZATION.md` — CP-SAT formulation;
- `docs/PHASE5_ALTERNATIVE_SCENARIOS.md` — scenario families dan ranking;
- `docs/FRONTEND_INTEGRATION.md` — UI/API mapping;
- `docs/GENERALITY_AUDIT.md` — audit penghapusan demo assumptions;
- `docs/REPOSITORY_INSPECTION.md` — baseline repository inspection;
- `docs/SCHEDULING_MODEL.md` — scheduling formulation awal.

## 28. Kesimpulan

Repository saat ini sudah memiliki working full-stack prototype dari upload spreadsheet sampai
traceable production promise decision. Data menentukan hasil: model menghitung duration dan
uncertainty, CP-SAT menghitung feasibility, scenario engine mencari alternatives, dan decision
policy memilih status berdasarkan hasil nyata.

Bagian engineering utama untuk MVP sudah ada. Kekurangan terbesar bukan lagi absennya pipeline,
melainkan kualitas/evidence data, production calendars dan constraints, governance model, serta
integration dan operational hardening.
