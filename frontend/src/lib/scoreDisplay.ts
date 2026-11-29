/**
 * Cách hiển thị điểm và trạng thái của một tiêu chí, và của cả hồ sơ.
 *
 * Vấn đề mà tệp này giải quyết
 * ----------------------------
 * `null` có nghĩa là "chưa chấm được", nhưng giao diện đang in nó thành `0%`
 * ở vài chỗ và `—` ở vài chỗ khác. Trong ví dụ HR báo: hai tiêu chí Docker và
 * CI hiện **"Chưa đáp ứng 0%"** trong khi thực tế máy chưa kết luận gì — không
 * có bằng chứng để bác bỏ, cũng không có để khẳng định.
 *
 * Với người đọc, "0%" và "chưa xác định" là hai kết luận trái ngược: một bên
 * nói ứng viên trượt, một bên nói chưa biết. Nhầm lẫn đó đắt hơn một nhãn xấu:
 * nó khiến HR loại ứng viên tốt vì một con số do giao diện tự bịa.
 *
 * Nguyên tắc ở đây: **không có điểm thì không hiện số**. Hiện trạng thái, và
 * nói rõ trạng thái đó nghĩa là gì.
 */

/** Bốn kết luận máy có thể đưa ra, cộng nhãn cho chúng. */
export const OUTCOME_LABELS: Record<string, string> = {
  STRONG_MATCH: 'Đáp ứng tốt',
  MATCH: 'Đáp ứng',
  UNCLEAR: 'Chưa rõ',
  NO_MATCH: 'Chưa đáp ứng',
};

/**
 * Điểm của một tiêu chí, hoặc `null` khi chưa có kết luận.
 *
 * `score === 0` là một kết luận thật ("đã đối chiếu và không đáp ứng") nên vẫn
 * hiển thị. Chỉ `null`/`undefined` mới là "chưa chấm".
 */
export function criterionScoreLabel(score: number | null | undefined, outcome?: string | null): string {
  if (score === null || score === undefined) {
    return OUTCOME_LABELS[outcome || 'UNCLEAR'] || OUTCOME_LABELS.UNCLEAR;
  }
  return `${score}%`;
}

/**
 * Điểm của một tiêu chí có phải "chưa chấm" không.
 *
 * Tách thành hàm riêng để mọi màn hình trả lời cùng một câu. Ba nơi trước đây
 * tự kiểm `!== null` theo ba cách khác nhau là lý do hai trong ba nơi hiện "0%".
 */
export function isCriterionUnscored(score: number | null | undefined): boolean {
  return score === null || score === undefined;
}

/**
 * Điểm tổng của hồ sơ: `null` khi không tiêu chí nào chấm được.
 *
 * Khác với `0` — `0` nghĩa là "đã chấm và không đạt tiêu chí nào".
 */
export function overallScoreLabel(score: number | null | undefined): string {
  if (score === null || score === undefined) return 'Chưa chấm được';
  return `${score}%`;
}

/**
 * Câu giải thích cho một hồ sơ chưa xếp hạng được.
 *
 * Ưu tiên nói **việc cần làm** hơn là mô tả trạng thái: "cần thêm bằng chứng"
 * hữu ích hơn "độ phủ thấp", và "CV không đọc được" phải khác "ứng viên thiếu
 * kỹ năng" vì hai việc phải làm hoàn toàn khác nhau.
 */
export function coverageExplanation(
  coverage: number | null | undefined,
  threshold: number,
  extractionReason?: string | null,
): string {
  if (extractionReason) {
    // Máy không đọc được CV: việc cần làm là xin lại bản khác, không phải đọc
    // và chấm. Nói bằng ngôn ngữ của người dùng, không phải mã lỗi.
    return 'CV không đọc được nội dung — cần ứng viên gửi lại bản có lớp văn bản.';
  }
  if (coverage === null || coverage === undefined) {
    return 'Hồ sơ chưa được chấm.';
  }
  if (coverage < threshold) {
    return `Mới đối chiếu được ${Math.round(coverage * 100)}% trọng số tiêu chí. Phần còn lại chưa đủ bằng chứng để kết luận.`;
  }
  return 'Đã đối chiếu đủ trọng số tiêu chí.';
}

/**
 * Trạng thái "CV không đọc được" có được suy ra từ dữ liệu không.
 *
 * Trả về lý do dạng mã (`EMPTY`, `TOO_SHORT`...) hoặc `null` nếu CV đọc được.
 * Bản ghi cũ không có trường này nên phải chịu được `undefined`.
 */
export function extractionFailureReason(
  extractionStatus?: string | null,
  extractionReason?: string | null,
): string | null {
  if (extractionStatus && extractionStatus !== 'OK') return extractionReason || extractionStatus;
  return null;
}
