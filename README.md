# NTX — Marketing Intelligence Platform

Nền tảng tích hợp **Phân tích dữ liệu Marketing, Dự báo hiệu quả chiến dịch bằng Học máy (ML/XAI), Hỗ trợ ra quyết định (What-If) và Quản lý khách hàng nội bộ (CRM + RBAC)**.

---

## 1. Cấu trúc thư mục dự án

```text
marketing-intelligence-platform/
├── backend/              # FastAPI, SQLAlchemy, Alembic migrations, ML inference & artifacts
├── frontend/             # React 18 + TypeScript + Vite (Public Website + Internal Portal)
├── ml/                   # Script kiểm định dữ liệu và huấn luyện mô hình ngoại tuyến
├── data/                 # Dữ liệu chiến dịch gốc (chỉ đọc) và dữ liệu đã chuẩn hóa
├── tests/                # Bộ kiểm thử tự động Backend (pytest)
├── docs/                 # Tài liệu kỹ thuật chuẩn (kiến trúc, ML, CRM/RBAC, vận hành)
├── docker-compose.yml    # Triển khai PostgreSQL 16 + Backend + Frontend
├── Dockerfile            # Đóng gói dịch vụ Backend
└── pytest.ini            # Cấu hình kiểm thử tự động
```

---

## 2. Kiến trúc chức năng chính

1. **Website công khai (`GUEST`):** Trang chủ, Giới thiệu, Danh mục 9 dịch vụ, Dự án, Liên hệ chung và Biểu mẫu yêu cầu tư vấn B2B (tự động tạo hồ sơ `Account`, `Contact`, `Lead` và bản ghi tư vấn trong CRM).
2. **Quản lý khách hàng nội bộ — CRM (`SALES_STAFF`, `SALES_MANAGER`, `ADMIN`):**
   - Quản lý `Account` & `Contact` (CRUD đầy đủ, che thông tin 2 tầng theo vai trò).
   - Quản lý `Lead` theo quy trình bán hàng 8 bước, chấm điểm ưu tiên (`0–100`) và cảnh báo quá hạn chăm sóc (`SLA`).
   - Ghi nhận tương tác, lịch chăm sóc (`Follow-ups`), lịch hẹn (`Appointments`), phân công phụ trách và xử lý liên hệ chung.
3. **Phân tích chiến dịch & Dự báo ML/XAI (`MARKETING_ANALYST`, `SALES_MANAGER`, `ADMIN`):**
   - Phân tích KPI, EDA đa chiều trên 36 cấu hình × 52 tuần (`1.872` quan sát, tách biệt hoàn toàn PII) và phễu chuyển đổi ẩn danh.
   - Nhập và chuẩn hóa bộ dữ liệu CSV kèm theo dõi nguồn gốc (`lineage`).
   - Dự báo `Conversions` & `ROAS` bằng hồi quy **Ridge `v2.0.0`** (2 chế độ `Config Estimation` và `Forecast t+1`), giải thích bằng quy gán hệ số tuyến tính và **Permutation Importance** (tắt khoảng Split Conformal ở runtime).
4. **Hỗ trợ ra quyết định (`What-If & Advisor`):**
   - Mô phỏng kịch bản ngân sách có điều kiện, tự động đề xuất 2 phương án cấu hình tốt hơn, so sánh song song kịch bản, tính điểm hòa vốn, cảnh báo ngoại suy ngoài dải lịch sử (`$81.64–$446.18/tuần`) và tổng hợp `Gợi ý & diễn giải` tất định.
5. **Quản trị & Kiểm toán (`ADMIN`, `SALES_MANAGER`):**
   - Phân quyền phẳng RBAC gồm 4 vai trò nội bộ (`ADMIN`, `SALES_MANAGER`, `SALES_STAFF`, `MARKETING_ANALYST`) với `27` mã quyền nguyên tử và nhật ký kiểm toán (`Audit Logs`).

---

## 3. Hướng dẫn cài đặt và chạy cục bộ

### Yêu cầu môi trường
- Python `3.11+` (khuyến nghị dùng môi trường ảo `.venv` tại thư mục gốc)
- Node.js `20+` & `npm`
- Docker Desktop (nếu chạy cụm PostgreSQL 16)

### Chạy Backend (FastAPI)
```powershell
# Khởi tạo nhanh CSDL demo cô lập (xem thêm chi tiết Docker/PostgreSQL ở docs/DEMO_RUNBOOK.md)
$env:DATABASE_URL="sqlite:///./backend/local_demo.db"
$env:MIP_JWT_SECRET_KEY="demo-local-session-secret-change-in-production-32chars"
$env:MIP_APP_ENV="development"
$env:MIP_REQUIRE_POSTGRESQL="0"
.\.venv\Scripts\python.exe backend/scripts/prepare_demo_database.py --database backend/local_demo.db
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```
- Health check: `http://127.0.0.1:8000/health`
- Swagger API Docs: `http://127.0.0.1:8000/docs`

### Chạy Frontend (React + Vite)
```powershell
Set-Location frontend
npm install
npm run dev -- --host localhost --port 5173
```
- Giao diện web: `http://localhost:5173`

### Kiểm thử & biên dịch
```powershell
# Kiểm thử ngoại tuyến Frontend & biên dịch sản xuất
Set-Location frontend
node tests/ac02-u1-auth-offline.test.mjs
node tests/ac02-u4-contracts-offline.test.mjs
node tests/ac02-ml-offline.test.mjs
node tests/verify_phase3g3d.mjs
npm run build
```

---

## 4. Danh mục tài liệu kỹ thuật

Toàn bộ tài liệu dự án được tổ chức gọn tại thư mục [`docs/`](docs/README.md):

- **Hướng dẫn trình diễn hệ thống:** [docs/DEMO_RUNBOOK.md](docs/DEMO_RUNBOOK.md)
- **Hệ thống thiết kế giao diện (Design System):** [DESIGN.md](DESIGN.md)
- **Kiến trúc & Thiết kế:** [docs/architecture/](docs/README.md#1-kiến-trúc--thiết-kế-docsarchitecture)
- **Phân tích, ML & Hỗ trợ quyết định:** [docs/analytics_ml/](docs/README.md#2-dữ-liệu-ml--hỗ-trợ-quyết-định-docsanalytics_ml)
- **CRM, RBAC & Giao diện:** [docs/product_crm/](docs/README.md#3-crm-phân-quyền--không-gian-làm-việc-docsproduct_crm)
- **Cài đặt, Sử dụng & Kiểm thử:** [docs/operations/](docs/README.md#4-vận-hành-cài-đặt--kiểm-thử-docsoperations)
