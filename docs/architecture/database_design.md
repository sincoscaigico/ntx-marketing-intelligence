# Thiết kế Cơ sở dữ liệu — Nền tảng NTX

Tài liệu mô tả cấu trúc cơ sở dữ liệu thực tế của hệ thống NTX theo hai bản migration Alembic (`0001`, `0002`), gồm **33 bảng** (32 bảng nghiệp vụ/hệ thống và bảng `alembic_version`), áp dụng thống nhất trên **PostgreSQL 16** (môi trường chính) và **SQLite** (môi trường demo cục bộ `backend/local_demo.db`).

---

## 1. Kiến trúc phân tách dữ liệu (Zero PII Boundary)

Cơ sở dữ liệu được chia thành **4 nhóm bảng** và giữ ranh giới tách biệt hoàn toàn giữa nhóm chứa thông tin cá nhân khách hàng (**CRM PII**) với nhóm phân tích/dự báo (**Campaign Analytics & ML**):

```mermaid
erDiagram
    roles ||--o{ role_permissions : has
    permissions ||--o{ role_permissions : granted_in
    roles ||--o{ users : assigned_to
    users ||--o| employees : links_to
    users ||--o{ refresh_sessions : owns
    users ||--o{ audit_logs : performs

    employees ||--o{ crm_accounts : owns
    crm_accounts ||--o{ contacts : contains
    crm_accounts ||--o{ leads : has
    contacts ||--o{ leads : primary_contact
    pipeline_stages ||--o{ leads : current_stage
    lead_sources ||--o{ leads : originates
    leads ||--o{ customer_needs : records
    leads ||--o{ interactions : logs
    leads ||--o{ follow_ups : schedules
    leads ||--o{ appointments : books
    leads ||--o{ status_histories : tracks
    leads ||--o{ consultation_requests : links_from
    consultation_requests ||--o{ consultation_request_services : selects
    services ||--o{ consultation_request_services : included_in

    users ||--o{ dataset_imports : uploads
    dataset_imports ||--o{ campaigns : contains
    campaigns ||--o{ campaign_weekly_metrics : records_weekly
    dataset_imports ||--o{ model_runs : trains_on
    model_runs ||--o{ model_evaluations : evaluates
```

---

## 2. Danh sách 33 bảng theo phân hệ

### 2.1. Xác thực, Nhân sự, Phân quyền RBAC & Kiểm toán (8 bảng)
| Bảng | Số cột | Khóa chính | Khóa ngoại chính | Vai trò |
|---|---:|---|---|---|
| `roles` | 6 | `id` | — | 4 vai trò chuẩn (`ADMIN`, `SALES_MANAGER`, `SALES_STAFF`, `MARKETING_ANALYST`). |
| `permissions` | 5 | `id` | — | Danh mục 27 mã quyền nguyên tử. |
| `role_permissions` | 4 | `id` | `role_id → roles.id`, `permission_id → permissions.id` | Bảng nối gán quyền cho từng vai trò (41 liên kết mặc định). |
| `users` | 14 | `id` | `role_id → roles.id` | Tài khoản đăng nhập nội bộ, mật khẩu băm, trạng thái khóa đăng nhập. |
| `employees` | 12 | `id` | `user_id → users.id` | Hồ sơ nhân sự kinh doanh/phân tích gắn 1-1 với tài khoản nội bộ. |
| `refresh_sessions` | 12 | `id` | `user_id → users.id` | Theo dõi phiên JWT Refresh Token và xoay vòng phiên an toàn. |
| `revoked_tokens` | 6 | `id` | `user_id → users.id` | Lưu danh sách mã phiên đã thu hồi khi đăng xuất hoặc thu hồi phiên. |
| `audit_logs` | 13 | `id` | `actor_user_id → users.id` | Nhật ký kiểm toán hệ thống & CRM (phạm vi toàn cục cho Admin, CRM cho Sales Manager). |

### 2.2. Tiếp nhận công khai & Danh mục dịch vụ (6 bảng)
| Bảng | Số cột | Khóa chính | Khóa ngoại chính | Vai trò |
|---|---:|---|---|---|
| `services` | 8 | `id` | — | Danh mục 9 dịch vụ công khai hiển thị trên website và biểu mẫu tư vấn. |
| `lead_sources` | 6 | `id` | — | Danh mục nguồn tiếp nhận (`WEBSITE`, `FACEBOOK`, `REFERRAL`, `PARTNER`...). |
| `pipeline_stages` | 6 | `id` | — | Danh mục 8 giai đoạn bán hàng từ `NEW_LEAD` đến `WON`/`LOST`. |
| `contact_inquiries` | 19 | `id` | — | Lưu yêu cầu liên hệ chung gửi từ website công khai kèm trạng thái đồng ý dữ liệu. |
| `public_intake_idempotency` | 8 | `id` | — | Khóa chống gửi trùng lặp biểu mẫu công khai. |
| `public_rate_limit_events` | 5 | `id` | — | Ghi nhận tần suất gửi biểu mẫu công khai phục vụ giới hạn lưu lượng. |

### 2.3. Quản trị khách hàng nội bộ — CRM B2B (13 bảng)
| Bảng | Số cột | Khóa chính | Khóa ngoại chính | Vai trò |
|---|---:|---|---|---|
| `crm_accounts` | 19 | `id` | `account_owner_employee_id → employees.id` | Hồ sơ doanh nghiệp/tổ chức khách hàng. |
| `contacts` | 13 | `id` | `account_id → crm_accounts.id` | Danh bạ người liên hệ (hỗ trợ che PII 2 tầng cho `SALES_STAFF`). |
| `leads` | 28 | `id` | `account_id`, `primary_contact_id`, `current_stage_id`, `lead_owner_employee_id`, `source_id` | Cơ hội kinh doanh theo quy trình 8 bước, gắn nguồn và nhân sự phụ trách. |
| `consultation_requests` | 24 | `id` | `account_id`, `contact_id`, `lead_id`, `source_id` | Yêu cầu tư vấn B2B gửi từ `/lien-he` (tự tạo Account/Contact/Lead). |
| `consultation_request_services` | 5 | `id` | `request_id → consultation_requests.id`, `service_id → services.id` | Danh sách dịch vụ khách chọn trong từng yêu cầu tư vấn. |
| `customer_needs` | 14 | `id` | `lead_id → leads.id`, `updated_by_employee_id → employees.id` | Nhu cầu, ngân sách dự kiến và mục tiêu tiếp thị của từng Lead. |
| `customer_need_histories` | 8 | `id` | `customer_need_id`, `lead_id`, `updated_by_employee_id` | Lịch sử chỉnh sửa hồ sơ nhu cầu khách hàng. |
| `interactions` | 11 | `id` | `lead_id`, `account_id`, `contact_id`, `employee_id`, `actor_user_id` | Lịch sử tương tác (gọi điện, email, gặp mặt) gắn với Lead. |
| `follow_ups` | 11 | `id` | `lead_id`, `assigned_employee_id`, `created_by_user_id` | Lịch chăm sóc định kỳ và theo dõi quá hạn SLA. |
| `appointments` | 14 | `id` | `lead_id`, `account_id`, `contact_id`, `host_employee_id` | Lịch hẹn tư vấn với khách hàng doanh nghiệp. |
| `status_histories` | 10 | `id` | `lead_id`, `from_stage_id`, `to_stage_id`, `changed_by_user_id` | Lịch sử chuyển giai đoạn bán hàng (kèm lý do khi chuyển nhanh/mở lại). |
| `account_assignments` | 9 | `id` | `account_id`, `previous_owner_employee_id`, `new_owner_employee_id`, `assigned_by_user_id` | Lịch sử phân công người phụ trách doanh nghiệp. |
| `lead_assignments` | 9 | `id` | `lead_id`, `previous_owner_employee_id`, `new_owner_employee_id`, `assigned_by_user_id` | Lịch sử phân công người phụ trách Lead. |

### 2.4. Dữ liệu chiến dịch, Phân tích & Theo dõi mô hình ML (5 bảng + 1 bảng hệ thống)
| Bảng | Số cột | Khóa chính | Khóa ngoại chính | Vai trò |
|---|---:|---|---|---|
| `dataset_imports` | 12 | `id` | `imported_by_user_id → users.id` | Lịch sử nhập tệp CSV, phiên bản kích hoạt (`is_active`), nguồn gốc (`lineage`) và mã SHA-256. |
| `campaigns` | 8 | `id` | `dataset_import_id → dataset_imports.id` | Danh mục 36 cấu hình chiến dịch (`CAMP_01..36`: `Funnel`, `Retargeting`, `Audience`, `Creative`). |
| `campaign_weekly_metrics` | 10 | `id` | `campaign_id_ref → campaigns.id` | 1.872 bản ghi hiệu suất theo tuần (`record_date`, `spend`, `audience_size`, `ctr`, `conversions`, `roas`, `derived_revenue`). |
| `model_runs` | 15 | `id` | `dataset_import_id → dataset_imports.id` | Danh mục phiên bản mô hình ML (`Ridge v2.0.0`), trạng thái và siêu dữ liệu huấn luyện. |
| `model_evaluations` | 12 | `id` | `model_run_id → model_runs.id` | Lưu các chỉ số đánh giá mô hình (`MAE`, `RMSE`, `R²`, `WAPE`) theo từng tác vụ và tập kiểm định. |
| `alembic_version` | 1 | `version_num` | — | Quản lý phiên bản migration CSDL hiện hành của Alembic. |

---

## 3. Ràng buộc toàn vẹn chính
- **Khóa ngoại & Toàn vẹn tham chiếu:** Bật `PRAGMA foreign_keys=ON` trên SQLite và khóa ngoại chuẩn trên PostgreSQL 16.
- **Chống trùng dữ liệu tuần:** Cặp `(campaign_id_ref, record_date)` duy nhất trong `campaign_weekly_metrics`.
- **Khóa đồng thời giao dịch:** Sử dụng `FOR NO KEY UPDATE` trên PostgreSQL 16 khi xoay vòng/thu hồi `refresh_sessions` và chuyển trạng thái nhạy cảm.
- **An toàn đường dẫn CSDL:** Tệp dữ liệu gốc và môi trường demo cô lập (`backend/local_demo.db`) được khởi tạo riêng qua `backend/scripts/prepare_demo_database.py`.
