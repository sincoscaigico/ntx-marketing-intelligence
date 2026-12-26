# Tài liệu kỹ thuật — NTX Marketing Intelligence Platform

Thư mục này chứa bộ tài liệu kỹ thuật cốt lõi của dự án, được tổ chức thành 4 nhóm chính cùng hướng dẫn trình diễn hệ thống:

- **Hướng dẫn trình diễn nhanh:** [DEMO_RUNBOOK.md](DEMO_RUNBOOK.md)

---

## 1. Kiến trúc & Thiết kế (`docs/architecture/`)
- [project_overview.md](architecture/project_overview.md) — Tổng quan dự án, mục tiêu và phạm vi
- [srs.md](architecture/srs.md) — Đặc tả yêu cầu phần mềm (SRS)
- [system_architecture.md](architecture/system_architecture.md) — Kiến trúc tổng thể hệ thống (FastAPI, PostgreSQL 16, React/Vite)
- [database_design.md](architecture/database_design.md) — Thiết kế cơ sở dữ liệu và lược đồ bảng
- [api_specification.md](architecture/api_specification.md) — Đặc tả giao diện lập trình REST API

## 2. Dữ liệu, ML & Hỗ trợ quyết định (`docs/analytics_ml/`)
- [data_dictionary_analytics.md](analytics_ml/data_dictionary_analytics.md) — Từ điển dữ liệu chiến dịch và định nghĩa KPI/EDA
- [ml_specification.md](analytics_ml/ml_specification.md) — Đặc tả mô hình học máy Ridge `v2.0.0`, chống rò rỉ và XAI
- [what_if_specification.md](analytics_ml/what_if_specification.md) — Đặc tả mô phỏng kịch bản What-If và biên ngoại suy
- [decision_engine_specification.md](analytics_ml/decision_engine_specification.md) — Đặc tả bộ quy tắc hỗ trợ quyết định và điểm hòa vốn

## 3. CRM, Phân quyền & Không gian làm việc (`docs/product_crm/`)
- [crm_workflow.md](product_crm/crm_workflow.md) — Quy trình bán hàng 8 bước, quản lý Lead/Account/Contact và SLA
- [role_permission_matrix.md](product_crm/role_permission_matrix.md) — Ma trận phân quyền phẳng RBAC (4 vai trò nội bộ, 27 mã quyền)
- [workspace_requirements.md](product_crm/workspace_requirements.md) — Yêu cầu giao diện Website công khai và Cổng nội bộ

## 4. Vận hành, Cài đặt & Kiểm thử (`docs/operations/`)
- [installation_guide.md](operations/installation_guide.md) — Hướng dẫn cài đặt môi trường và chạy dịch vụ
- [containerization_guide.md](operations/containerization_guide.md) — Hướng dẫn đóng gói và triển khai Docker PostgreSQL 16
- [user_guide.md](operations/user_guide.md) — Hướng dẫn sử dụng theo từng vai trò
- [testing_strategy.md](operations/testing_strategy.md) — Chiến lược kiểm thử tự động và kiểm thử toàn trình
