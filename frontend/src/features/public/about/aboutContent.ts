/**
 * Grounded editorial content for the Public About Page (/about)
 * Strict content policy:
 * - Zero fabricated founding year, years of experience, headcount, office address,
 *   awards, certifications, client portfolios, testimonials, or ROAS/revenue claims.
 * - Capabilities section dynamically binds to real Backend services from GET /api/v1/public/services.
 */

export interface AboutPillar {
  readonly label: string;
  readonly summary: string;
}

export interface PhilosophyPrinciple {
  readonly index: string;
  readonly title: string;
  readonly description: string;
}

export interface MethodologyStep {
  readonly step: string;
  readonly title: string;
  readonly description: string;
}

export const ABOUT_HERO_PILLARS: readonly AboutPillar[] = [
  {
    label: "Chiến lược kênh",
    summary: "Xác lập cấu trúc kênh và mục tiêu tăng trưởng gắn chặt với bài toán kinh doanh.",
  },
  {
    label: "Thực thi đồng bộ",
    summary: "Triển khai nhất quán từ nền tảng website, nội dung đến chiến dịch đa kênh.",
  },
  {
    label: "Phân tích chiến dịch (BI)",
    summary: "Chuẩn hóa dữ liệu lịch sử theo tầng phễu, tệp đối tượng và cấu hình chiến dịch.",
  },
  {
    label: "Dự báo & Mô phỏng kịch bản",
    summary: "Lượng hóa yếu tố tác động, mô phỏng ngân sách và đối chiếu phương án trước khi chi tiền.",
  },
];

export const ABOUT_PHILOSOPHY_PRINCIPLES: readonly PhilosophyPrinciple[] = [
  {
    index: "01",
    title: "Mọi quyết định ngân sách đều cần bằng chứng đối chiếu",
    description:
      "Loại bỏ cách phân bổ cảm tính hoặc chạy theo biến động ngắn hạn; mọi phương án ưu tiên đều được đặt trên dữ liệu quan sát thực tế và giả định minh bạch.",
  },
  {
    index: "02",
    title: "Một chuẩn đo thống nhất xuyên suốt các tầng phễu",
    description:
      "Chi tiêu, tương tác, chuyển đổi và hiệu suất hoàn vốn quảng cáo được đọc đồng thời trong đúng bối cảnh phễu để tránh đánh giá phiến diện từng chỉ số đơn lẻ.",
  },
  {
    index: "03",
    title: "Phân tách rạch ròi giữa dữ liệu thực tế và kịch bản giả định",
    description:
      "Mỗi tập dữ liệu đều có ranh giới quan sát. NTX tách bạch rõ dữ liệu quan sát thực tế, chỉ số dẫn xuất theo công thức và kết quả mô phỏng ngoại suy.",
  },
  {
    index: "04",
    title: "Khuyến nghị giải trình được, nói không với \"hộp đen\"",
    description:
      "Thay vì đưa ra kết luận chung chung, mọi đề xuất đều chỉ rõ yếu tố chi phối, giả định biên lợi nhuận và mức độ ưu tiên để lãnh đạo trực tiếp kiểm chứng.",
  },
  {
    index: "05",
    title: "Mô hình định lượng đồng hành cùng quyết định quản trị",
    description:
      "Hệ thống dự báo và mô phỏng kịch bản giúp ban lãnh đạo kiểm chứng phương án trên dữ liệu lịch sử thực tế để tự tin phân bổ nguồn lực tối ưu.",
  },
];

export const ABOUT_METHODOLOGY_STEPS: readonly MethodologyStep[] = [
  {
    step: "01",
    title: "Hiểu mục tiêu kinh doanh",
    description:
      "Làm rõ bài toán tăng trưởng, mô hình bán hàng, phân khúc khách hàng trọng tâm và các ràng buộc nguồn lực của doanh nghiệp.",
  },
  {
    step: "02",
    title: "Xác định nhu cầu tiếp thị ưu tiên",
    description:
      "Khoanh vùng đúng nhóm dịch vụ cần thiết giữa nền tảng số, kênh tiếp cận khách hàng mới, giữ chân khách hàng và đo lường dữ liệu.",
  },
  {
    step: "03",
    title: "Phân tích dữ liệu và bối cảnh liên quan",
    description:
      "Rà soát hiện trạng kênh, chất lượng theo dõi chuyển đổi và dữ liệu chiến dịch hiện có để nhận diện điểm nghẽn có thể kiểm chứng.",
  },
  {
    step: "04",
    title: "Đề xuất phương án phù hợp",
    description:
      "Xây dựng kế hoạch triển khai theo từng giai đoạn với phạm vi công việc, giả định ban đầu và hệ chỉ số đánh giá thống nhất.",
  },
  {
    step: "05",
    title: "Triển khai và giám sát đồng bộ",
    description:
      "Tổ chức thực thi các hạng mục đã chốt, đảm bảo sự liên thông giữa thông điệp, trải nghiệm trang đích và hệ thống đo lường.",
  },
  {
    step: "06",
    title: "Đánh giá và cải thiện liên tục",
    description:
      "Tổng hợp kết quả theo chu kỳ, đối chiếu với giả định ban đầu và cập nhật phương án tối ưu cho giai đoạn kế tiếp.",
  },
];

const PUBLIC_CATEGORY_DISPLAY_LABELS: Readonly<Record<string, string>> = {
  "Marketing Intelligence": "Phân tích & Dự báo dữ liệu",
  "Digital Marketing": "Tiếp thị số đa kênh",
  "Website & Digital Solutions": "Chuyển đổi số & Website",
};

/**
 * Maps raw Backend `service.category` strings to NTX UI display labels
 * without altering the underlying API lookup/filter keys.
 */
export function getPublicCategoryDisplayLabel(category: string): string {
  return PUBLIC_CATEGORY_DISPLAY_LABELS[category] ?? category;
}

export const CAPABILITY_CATEGORY_NOTES: Record<string, string> = {
  "Digital Marketing":
    "Các giải pháp hoạch định và triển khai kênh tiếp cận khách hàng, xây dựng nội dung và tối ưu chuyển đổi trên môi trường số.",
  "Website & Digital Solutions":
    "Nền tảng website chuẩn chuyển đổi và liên thông quản trị khách hàng tạo hạ tầng vững chắc cho tăng trưởng.",
  "Marketing Intelligence":
    "Hệ thống phân tích chiến dịch đa chiều, dự báo doanh thu & ROAS và mô phỏng kịch bản ngân sách trước khi quyết định chi tiền.",
};

