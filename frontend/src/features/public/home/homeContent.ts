/**
 * Editorial content definitions for the Public Homepage.
 * Rules:
 * - Zero fabricated KPIs, ROAS figures, client counts, or fictional testimonials.
 * - Zero invented company addresses, phone numbers, legal entities, or social links.
 * - Services catalog is NEVER hardcoded here; it is fetched live from GET /api/v1/public/services.
 */

export interface DisciplineItem {
  readonly code: string;
  readonly title: string;
  readonly summary: string;
}

export interface IntroPillar {
  readonly title: string;
  readonly description: string;
}

export interface WorkflowStage {
  readonly step: string;
  readonly title: string;
  readonly description: string;
}

export interface DataCapability {
  readonly title: string;
  readonly description: string;
}

export interface DifferentiatorItem {
  readonly title: string;
  readonly description: string;
}

export interface EditorialInsightBrief {
  readonly id: string;
  readonly topic: string;
  readonly title: string;
  readonly summary: string;
}

export const HERO_DISCIPLINES: readonly DisciplineItem[] = [
  {
    code: "01",
    title: "NTX Analytics — Chuẩn hóa dữ liệu thực tế",
    summary:
      "Hợp nhất bức tranh hiệu suất theo tầng phễu, tệp đối tượng, mức độ cá nhân hóa và kịch bản bám đuổi để loại bỏ báo cáo rời rạc.",
  },
  {
    code: "02",
    title: "NTX Predictive Lab — Dự phóng có giải thích & giới hạn tin cậy",
    summary:
      "Chỉ rõ yếu tố nào tác động tới ước lượng chuyển đổi và ROAS trong vùng dữ liệu lịch sử, kèm cảnh báo khi kịch bản vượt ngưỡng quan sát.",
  },
  {
    code: "03",
    title: "NTX Decision Hub — Đối chiếu kịch bản & chốt hành động",
    summary:
      "So sánh trực diện nhiều phương án ngân sách với ngưỡng hòa vốn và bộ quy tắc minh bạch trước khi doanh nghiệp cam kết giải ngân.",
  },
];

export const INTRO_PILLARS: readonly IntroPillar[] = [
  {
    title: "Dành cho doanh nghiệp cần kỷ luật ngân sách",
    description:
      "Đồng hành cùng doanh nghiệp B2B và thương hiệu dịch vụ muốn chuẩn hóa hệ thống tiếp thị số, nâng cao chất lượng cơ hội kinh doanh và kiểm soát hiệu quả từng khoản chi.",
  },
  {
    title: "Giải quyết dứt điểm quyết định cảm tính",
    description:
      "Chấm dứt tình trạng báo cáo rời rạc giữa các kênh, điều chỉnh ngân sách theo phỏng đoán và thiếu căn cứ đối chiếu khi cần mở rộng hoặc tái phân bổ chiến dịch.",
  },
  {
    title: "Tăng độ chắc chắn trước khi xuống tiền",
    description:
      "Chuyển hóa dữ liệu vận hành thành các phương án có giả định và ranh giới rủi ro rõ ràng, giúp ban lãnh đạo cân nhắc thấu đáo trước khi phê duyệt ngân sách.",
  },
];

export const WORKFLOW_STAGES: readonly WorkflowStage[] = [
  {
    step: "01",
    title: "Hiểu mục tiêu & bối cảnh doanh nghiệp",
    description:
      "Làm rõ sản phẩm, chân dung khách hàng mục tiêu, chu kỳ bán hàng và ranh giới ngân sách hiện có.",
  },
  {
    step: "02",
    title: "Phân tích thị trường & dữ liệu chiến dịch",
    description:
      "Rà soát hiện trạng kênh số, cấu trúc phễu chuyển đổi và dữ liệu lịch sử để xác định điểm nghẽn ưu tiên.",
  },
  {
    step: "03",
    title: "Hoạch định chiến lược tiếp thị",
    description:
      "Lựa chọn tổ hợp dịch vụ phù hợp, thiết kế thông điệp, lộ trình triển khai và hệ chỉ số theo dõi đầu ra.",
  },
  {
    step: "04",
    title: "Triển khai & giám sát chiến dịch",
    description:
      "Vận hành đồng bộ các kênh đã thống nhất, kiểm soát chất lượng trang đích, nội dung và tín hiệu đo lường.",
  },
  {
    step: "05",
    title: "Phân tích kết quả & tối ưu quyết định",
    description:
      "Đánh giá biến động theo từng cấu hình chiến dịch, cập nhật giả định và đề xuất điều chỉnh cho chu kỳ kế tiếp.",
  },
];

export const DATA_CAPABILITIES: readonly DataCapability[] = [
  {
    title: "NTX Analytics — Hiệu suất đa chiều trên cùng chuẩn đo",
    description:
      "Đọc đồng thời chi tiêu, mức độ tương tác, chuyển đổi và hiệu suất hoàn vốn quảng cáo theo cấu trúc thống nhất thay vì các chỉ số rời rạc.",
  },
  {
    title: "Bóc tách tầng phễu & tệp đối tượng",
    description:
      "Phân tách rõ tín hiệu giữa nhóm tiếp cận mới và nhóm bám đuổi để định vị đúng mắt xích cần tối ưu ngân sách hoặc thông điệp.",
  },
  {
    title: "Đối chiếu cấu hình chiến dịch có kiểm soát",
    description:
      "So sánh khách quan tác động của mức độ cá nhân hóa sáng tạo, cơ chế retargeting và phân khúc đối tượng trên dữ liệu thực nghiệm.",
  },
  {
    title: "NTX Predictive Lab & NTX Decision Hub",
    description:
      "Kiểm thử kịch bản What-If, giải thích trọng số yếu tố tác động và đối chiếu ngưỡng hòa vốn trước khi doanh nghiệp phê duyệt điều chỉnh ngân sách.",
  },
];

export const DIFFERENTIATORS: readonly DifferentiatorItem[] = [
  {
    title: "Quyết định có cấu trúc, loại bỏ cảm tính",
    description:
      "Mỗi khuyến nghị đều bắt đầu từ câu hỏi quản trị cụ thể, nguồn dữ liệu đầu vào rõ ràng và bộ tiêu chí đánh giá thống nhất.",
  },
  {
    title: "Nói không với AI \"hộp đen\"",
    description:
      "Phân tách rạch ròi dữ liệu quan sát thực tế, chỉ số dẫn xuất và kịch bản giả định; luôn chỉ rõ giới hạn tin cậy khi thử nghiệm vượt vùng dữ liệu lịch sử.",
  },
  {
    title: "Đo lường bám sát hiệu quả kinh doanh",
    description:
      "Ưu tiên những chỉ số phản ánh chất lượng tăng trưởng và hiệu suất phân bổ ngân sách thay vì các con số hiển thị bề nổi.",
  },
  {
    title: "Đồng bộ chiến lược, thực thi và dữ liệu",
    description:
      "Hoạch định kênh, triển khai chiến dịch và phân tích định lượng vận hành trên cùng một ngôn ngữ dữ liệu, loại bỏ độ trễ giữa báo cáo và hành động.",
  },
  {
    title: "Quyền chủ động thuộc về ban lãnh đạo",
    description:
      "Mọi phương án đều kèm giả định, lý do và cảnh báo rủi ro minh bạch để lãnh đạo doanh nghiệp tự tin chọn lựa bước đi phù hợp nhất.",
  },
  {
    title: "Tiếp cận trực tiếp, không rào cản tài khoản",
    description:
      "Doanh nghiệp có thể tra cứu danh mục giải pháp và đặt lịch trao đổi chuyên môn ngay trên website mà không cần đăng ký tài khoản phức tạp.",
  },
];

export const EDUCATIONAL_INSIGHTS: readonly EditorialInsightBrief[] = [
  {
    id: "roas-and-funnel-context",
    topic: "Đo lường hiệu quả",
    title: "Ảo giác ROAS tổng hợp: Vì sao tối ưu theo một con số dễ làm hẹp đầu phễu",
    summary:
      "ROAS bề mặt thường ưu ái nhóm bám đuổi và che khuất sự chênh lệch chi phí tiếp cận khách mới. Khung đọc ROAS gắn bối cảnh phễu và ngưỡng chi tiêu dành cho lãnh đạo.",
  },
  {
    id: "personalization-creative-vs-retargeting",
    topic: "Phân tích chiến dịch",
    title: "Bóc tách đóng góp của nội dung sáng tạo và retargeting trước khi tăng ngân sách",
    summary:
      "Thay đổi đồng thời nhiều biến số khiến đội ngũ không biết yếu tố nào thực sự tạo chuyển đổi. Cách thiết lập nhóm đối chiếu để đọc tín hiệu đáng tin cậy hơn.",
  },
  {
    id: "ml-decision-support-boundaries",
    topic: "Hỗ trợ quyết định",
    title: "Khi nào nên tin mô phỏng What-If — và khi nào cần dừng trước ngưỡng ngoại suy",
    summary:
      "Mô hình định lượng giúp kiểm thử nhanh nhiều phương án phân bổ ngân sách trong vùng lịch sử, nhưng đòi hỏi cảnh báo ngoại suy rõ ràng và phán đoán thị trường của con người.",
  },
];
