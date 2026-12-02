// Chọn mục tiêu cho một lần ghi verdict hàng loạt.
//
// Vì sao tách khỏi component: đây là chỗ dễ sai nhất của thao tác hàng loạt, mà
// sai ở đây thì ghi nhầm lên hồ sơ thật. Một hàm thuần thì kiểm được bằng
// `node --test` — không cần Next server, không cần Chromium — nên luật "dòng nào
// được ghi" có test thật chạy trên CI thay vì chỉ được tin.
//
// Hai bất biến:
//   1. Không có `result_id` thì không có gì để ghi. Hứa ghi rồi bỏ qua là cách
//      khiến HR tin nhầm vào một con số tiến độ.
//   2. Kết luận đã trùng với ý HR thì không ghi lại. Ghi nó chỉ tạo thêm một
//      dòng "đồng ý với máy" — làm loãng đúng tập nhãn dùng để đo chất lượng
//      (`rule_precision` trong rule-reach), tức là tự bóp méo thước đo của mình.

export type VerdictOutcome = 'MATCH' | 'NO_MATCH';

export interface VerdictCandidateRow {
  applicationId: string;
  candidateName: string;
}

export interface VerdictCandidateResult {
  result_id?: string | null;
  outcome?: string | null;
}

export interface VerdictTarget {
  applicationId: string;
  resultId: string;
  name: string;
}

/**
 * @param rows       những dòng HR đang nhìn thấy
 * @param resultFor  tra kết quả của tiêu chí đang mở cho một hồ sơ
 * @param outcome    kết luận HR định ghi cho cả loạt
 */
export function pickVerdictTargets(
  rows: readonly VerdictCandidateRow[],
  resultFor: (applicationId: string) => VerdictCandidateResult | undefined | null,
  outcome: VerdictOutcome,
): VerdictTarget[] {
  const seen = new Set<string>();
  const targets: VerdictTarget[] = [];
  for (const row of rows) {
    const result = resultFor(row.applicationId);
    const resultId = result?.result_id;
    if (!resultId) continue;
    // Cùng một result_id hai lần thì lần ghi thứ hai đè lên lần thứ nhất, và
    // tiến độ (2/2) báo xong trong khi thực ra chỉ một dòng đổi.
    if (seen.has(resultId)) continue;
    if (result?.outcome === outcome) continue;
    seen.add(resultId);
    targets.push({ applicationId: row.applicationId, resultId, name: row.candidateName });
  }
  return targets;
}
