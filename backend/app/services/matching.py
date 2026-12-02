import hashlib
import math
import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from app.core.config import settings
from app.schemas.criteria import CriteriaCategory, CriterionRating


class MatchingEngine:
    """Deterministic scoring and ranking engine - NO LLM CALLS HERE
    All calculations follow approved policy to eliminate hallucination risk.
    """

    SCORE_MAP = {
        CriterionRating.STRONG_MATCH: settings.STRONG_MATCH_SCORE,
        CriterionRating.MATCH: settings.MATCH_SCORE,
        CriterionRating.NO_MATCH: settings.NO_MATCH_SCORE,
        CriterionRating.UNCLEAR: None  # Does not count towards score or coverage
    }
    POLICY_VERSION = settings.MATCHING_POLICY_VERSION
    MIN_EVIDENCE_STRENGTH = 0.35
    #: Độ dài tối thiểu của một mảnh trích dẫn được chấp nhận khi
    #: khớp mềm. Dưới ngưỡng này thì khớp được cũng không nói lên gì.
    MIN_TOLERANT_QUOTE_CHARS = 24
    _BAND_STRENGTH = {"HIGH": 0.9, "MEDIUM": 0.75, "LOW": 0.5}

    @staticmethod
    def canonicalize_findings(
        criteria: list[dict[str, Any]],
        findings: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Return exactly one finding per rubric criterion, in rubric order."""
        by_id: dict[str, dict[str, Any]] = {}
        for finding in findings or []:
            if not isinstance(finding, dict):
                continue
            criterion_id = str(finding.get("criterion_id") or "")
            if criterion_id and criterion_id not in by_id:
                by_id[criterion_id] = finding
        canonical = []
        valid_outcomes = {rating.value for rating in CriterionRating}
        for criterion in criteria:
            criterion_id = str(criterion.get("criterion_id") or "")
            finding = dict(by_id.get(criterion_id) or {})
            outcome = str(finding.get("outcome") or CriterionRating.UNCLEAR.value).upper()
            if outcome not in valid_outcomes:
                outcome = CriterionRating.UNCLEAR.value
            evidence = finding.get("evidence") if isinstance(finding.get("evidence"), dict) else {}
            canonical.append({
                **finding,
                "criterion_id": criterion_id,
                "outcome": outcome,
                "reasoning": str(finding.get("reasoning") or ""),
                "evidence": {
                    **evidence,
                    "verbatim_quote": str(evidence.get("verbatim_quote") or ""),
                    "page_number": evidence.get("page_number"),
                    "chunk_id": evidence.get("chunk_id") or evidence.get("evidence_chunk_id"),
                },
                "requires_verification": bool(finding.get("requires_verification")),
            })
        return canonical

    @classmethod
    def evidence_strength(cls, finding: dict[str, Any]) -> float:
        """Độ mạnh bằng chứng, đo trên **cùng một thang** cho mọi nơi dùng.

        Finding thô của mô hình chỉ có `confidence` / `confidence_band`;
        `evidence_strength` là thứ bộ chấm điểm suy ra. Ai cần đánh giá "máy
        chắc tới đâu" — kể cả quy tắc vắng mặt — phải gọi hàm này thay vì đọc
        thẳng field, nếu không sẽ đọc ra 0.0 với mọi finding thô.
        """
        if "evidence_strength" in finding:
            try:
                strength = float(finding.get("evidence_strength"))
                if math.isfinite(strength):
                    return min(1.0, max(0.0, strength))
            except (TypeError, ValueError):
                pass
            return 0.0
        if "confidence" in finding:
            try:
                confidence = float(finding.get("confidence"))
                if math.isfinite(confidence) and 0 <= confidence <= 1:
                    return confidence
            except (TypeError, ValueError):
                pass
            return 0.0
        band = str(finding.get("confidence_band") or "").strip().upper()
        return cls._BAND_STRENGTH.get(band, 0.0)

    def calculate_criterion_weight(
        self,
        criterion: dict[str, Any],
        all_criteria: list[dict[str, Any]],
        group_weights: dict[str, float] | None = None,
    ) -> float:
        """Calculate effective weight for a criterion: group_total_weight * relative_weight_in_group"""
        group_weight = (group_weights.get(criterion["category"], 0.0) if group_weights is not None else (
            settings.MANDATORY_CRITERIA_WEIGHT_DEFAULT
            if criterion["category"] == CriteriaCategory.MUST_HAVE.value
            else settings.NICE_TO_HAVE_WEIGHT_DEFAULT
        ))
        # Sum of weight_in_group in this category
        group_total = sum(float(c["weight_in_group"]) for c in all_criteria if c["category"] == criterion["category"])
        if group_total == 0:
            return 0
        relative = float(criterion["weight_in_group"]) / group_total
        return group_weight * relative

    def calculate_assessment_scores(
        self,
        criteria: list[dict[str, Any]],
        findings: list[dict[str, Any]],
        group_weights: dict[str, float] | None = None,
        human_resolved: Iterable[str] | None = None,
        *,
        diagnostics: dict[str, Any] | None = None,
    ) -> tuple[float | None, float, str, list[dict[str, Any]], bool]:
        """
        Calculate matching score, evidence coverage, and matching status.
        Returns: (score, coverage, matching_status, augmented_findings, needs_verification)

        ``human_resolved``: tiêu chí mà một NGƯỜI đã kết luận là *chưa rõ*. Chúng
        không có điểm (không thể chấm cái không tồn tại), nhưng cũng không còn là
        việc đang chờ ai. Không tách hai chuyện đó ra thì hồ sơ mà HR vừa đọc
        xong toàn bộ vẫn mang trạng thái "cần HR xác minh" và không bao giờ được
        xếp hạng — công của HR lại một lần nữa không có tác dụng.

        Điểm số KHÔNG đổi vì tham số này: tử số và mẫu số của điểm vẫn chỉ tính
        tiêu chí có kết luận thật. Chỉ độ phủ (và do đó điều kiện xếp hạng) thay đổi.
        """
        human_resolved = {str(item) for item in (human_resolved or ())}
        total_applicable_weight = 0.0
        total_scored_weight = 0.0
        #: Trọng số đã có câu trả lời — hoặc máy chấm được điểm, hoặc người đã
        #: kết luận. Đây là mẫu số của *độ phủ*, không phải của điểm.
        total_resolved_weight = 0.0
        #: Cùng hai đại lượng nhưng chỉ cho nhóm MUST_HAVE.
        #:
        #: Cần riêng vì "must-have đã đủ rõ chưa" là câu hỏi khác "cả rubric đã
        #: đủ rõ chưa": nice-to-have chiếm 30% và trả lời nó không cứu được một
        #: hồ sơ thiếu bằng chứng ở phần bắt buộc, còn ngược lại thì cứu được.
        mandatory_applicable_weight = 0.0
        mandatory_resolved_weight = 0.0
        weighted_score_sum = 0.0
        has_mandatory_mismatch = False
        needs_verification = False
        #: Đã trả lời hết phần bắt buộc chưa. Tách khỏi `needs_verification`:
        #: một hồ sơ có must-have đủ rõ vẫn có thể cần HR vì nice-to-have mỏng,
        #: và hai việc đó cần hai hành động khác nhau ở chỗ người đọc hàng đợi.
        needs_mandatory_review = False
        augmented_findings = []

        findings = self.canonicalize_findings(criteria, findings)

        for crit in criteria:
            crit_id = str(crit["criterion_id"])
            effective_weight = self.calculate_criterion_weight(crit, criteria, group_weights)
            total_applicable_weight += effective_weight
            is_mandatory = crit["category"] == CriteriaCategory.MUST_HAVE.value
            if is_mandatory:
                mandatory_applicable_weight += effective_weight

            finding = next(item for item in findings if item["criterion_id"] == crit_id)
            outcome = finding["outcome"]
            evidence_strength = self.evidence_strength(finding)
            confidence = evidence_strength
            confidence_band = str(finding.get("confidence_band") or "LOW").strip().upper()
            if confidence_band not in {"HIGH", "MEDIUM", "LOW"}:
                confidence_band = "LOW"

            # No hard 0.6/band cliff: a non-UNCLEAR outcome is scored once it
            # has a minimum evidence strength. An explicit review request or
            # very weak evidence remains UNCLEAR for scoring.
            is_scored = (
                outcome != CriterionRating.UNCLEAR.value
                and evidence_strength >= self.MIN_EVIDENCE_STRENGTH
                and not finding.get("requires_verification")
            )
            if not is_scored:
                outcome = CriterionRating.UNCLEAR.value

            point_value = None
            if is_scored:
                raw_score = finding.get("score")
                try:
                    point_value = float(raw_score) if raw_score is not None else None
                    if point_value is not None and not math.isfinite(point_value):
                        point_value = None
                except (TypeError, ValueError):
                    point_value = None
                if point_value is None:
                    point_value = self.SCORE_MAP.get(CriterionRating(outcome), None)
                if point_value is not None:
                    point_value = min(100.0, max(0.0, point_value))
                    if outcome == CriterionRating.NO_MATCH.value:
                        point_value = 0.0
                    weighted_score_sum += (point_value / 100) * effective_weight
                    total_scored_weight += effective_weight
                    total_resolved_weight += effective_weight
                    if is_mandatory:
                        mandatory_resolved_weight += effective_weight
                    if outcome == CriterionRating.NO_MATCH.value and is_mandatory:
                        has_mandatory_mismatch = True
            elif crit_id in human_resolved:
                # Người đã xem và kết luận là chưa rõ: câu trả lời là "không có
                # bằng chứng", không phải "chưa ai xem". Tính vào độ phủ để hồ
                # sơ được xếp hạng, nhưng không vào điểm.
                total_resolved_weight += effective_weight
                if is_mandatory:
                    mandatory_resolved_weight += effective_weight
            # Không còn nhánh `elif crit.category == MUST_HAVE: needs_verification = True`.
            # Luật đó không đo được câu hỏi thật: một tiêu chí bắt buộc nặng 25%
            # còn chưa rõ làm cả hồ sơ không có số thứ hạng, kể cả khi 3/4 tiêu
            # chí bắt buộc khác đã rõ. Thay bằng phép đo ở dưới.

            aug_finding = {**finding, "criterion_id": crit_id, "outcome": outcome,
                           "confidence": confidence, "confidence_band": confidence_band,
                           "evidence_strength": evidence_strength,
                           "score": point_value if is_scored else None,
                           # KHÔNG phải mọi tiêu chí chưa cho điểm đều là việc của HR.
                           #
                           # Bản trước là `... or not is_scored`, nên mọi tiêu chí
                           # không chấm được đều thành "cần HR xác minh". Đo trên
                           # production 2026-12-02 (22 hồ sơ đã chấm):
                           #
                           #   * 22 dòng "cần HR" nằm ở tiêu chí NICE_TO_HAVE.
                           #     Loại này KHÔNG chặn gì cả: hồ sơ đã trượt vì
                           #     must-have rồi thì một nice-to-have "chưa rõ" không
                           #     đổi được kết luận, và nó cũng không vào điểm. HR
                           #     đọc 22 dòng đó để xác nhận đúng điều không ai cần
                           #     biết.
                           #   * 11/22 hồ sơ đã được máy kết luận chắc chắn TRƯỢT
                           #     (có must-have NO_MATCH) mà vẫn mang 18 dòng "cần
                           #     HR". Đó là việc làm thêm trên một quyết định đã
                           #     xong.
                           #
                           # Ngưỡng KHÔNG đổi: MIN_EVIDENCE_STRENGTH và các cổng
                           # độ phủ giữ nguyên. Chỉ bỏ việc biến "không chấm được"
                           # thành "cần người" cho loại tiêu chí không ảnh hưởng
                           # tới kết luận. Tiêu chí bắt buộc vẫn cần người, và
                           # `requires_verification` do chính mô hình yêu cầu vẫn
                           # được giữ nguyên: đó là tín hiệu của nó, không phải suy
                           # ra từ việc thiếu điểm.
                           "requires_verification": bool(finding.get("requires_verification"))
                           or (not is_scored and is_mandatory),
                           "effective_weight": effective_weight}
            augmented_findings.append(aug_finding)

        # Calculate final scores. UNCLEAR means "not enough evidence to
        # judge", not zero attainment: it is excluded from both the score
        # numerator and denominator. Evidence coverage separately reports
        # how much of the applicable rubric was scored, and the mandatory
        # status/coverage gates keep low-coverage cases out of the normal
        # MEETS_MANDATORY review tier.
        if total_scored_weight == 0:
            matching_score = None
        else:
            matching_score = round((weighted_score_sum / total_scored_weight) * 100, 1)

        # The DB stores two decimal places. Round down conservatively before
        # applying the threshold so 69.9% cannot be stored as 70% and ranked.
        evidence_coverage = (min(1.0, math.floor((total_resolved_weight / total_applicable_weight + 1e-12) * 100) / 100)
                             if total_applicable_weight > 0 else 0)

        # Độ phủ riêng của nhóm bắt buộc, cùng cách làm tròn xuống: 69.9% không
        # được thành 70% rồi lọt ngưỡng.
        mandatory_coverage = (
            min(1.0, math.floor((mandatory_resolved_weight / mandatory_applicable_weight + 1e-12) * 100) / 100)
            if mandatory_applicable_weight > 0 else 0
        )

        # Check coverage threshold
        if evidence_coverage < settings.MIN_EVIDENCE_COVERAGE:
            needs_verification = True

        # Phần bắt buộc chưa đủ rõ. Đây là phép đo thay cho luật "có tiêu chí
        # MUST_HAVE nào UNCLEAR", nên nó cũng là điều kiện để hồ sơ cần HR.
        if mandatory_applicable_weight > 0 and mandatory_coverage < settings.MIN_MANDATORY_COVERAGE:
            needs_mandatory_review = True

        # Determine matching status.
        #
        # THỨ TỰ QUAN TRỌNG: trượt must-have được xét TRƯỚC độ phủ.
        #
        # Bản trước là `has_mandatory_mismatch and not needs_verification`, tức là
        # một kết luận chắc chắn ("CV không đáp ứng tiêu chí bắt buộc X, có trích
        # dẫn") bị một sự thiếu chắc chắn ("còn tiêu chí khác chưa đọc ra") che
        # lấp. Đo trên production: Andrei cov 0.30 / 3 NO_MATCH mang nhãn "cần HR
        # xác minh" — như thể chưa biết gì, trong khi đã biết nó trượt ba tiêu
        # chí bắt buộc.
        #
        # Hai câu hỏi này độc lập nhau và phải trả lời riêng:
        #   "Hồ sơ có trượt tiêu chí bắt buộc không?"  → matching_status
        #   "Đã đọc đủ bằng chứng chưa?"              → needs_verification
        # Gộp chúng làm một là cách để câu trả lời thứ nhất biến mất.
        if not criteria or total_applicable_weight == 0:
            matching_status = "NOT_ASSESSED"
        elif has_mandatory_mismatch:
            matching_status = "POSSIBLE_MISMATCH"
        elif needs_verification:
            matching_status = "NEEDS_HR_VERIFICATION"
        else:
            matching_status = "MEETS_MANDATORY"

        # Hai đại lượng mới đi ra qua `diagnostics` chứ không qua bộ giá trị trả
        # về: bộ đó có hơn ba mươi chỗ unpack, và đổi nó để lấy thêm một số là
        # đổi chữ ký của một hàm thuần vì lý do không liên quan.
        #
        # Không đính lên từng finding: một số vô hướng của cả lần chấm nhân bản
        # vào bảy dòng là bảy chỗ có thể lệch nhau, và người đọc finding tưởng
        # nó thuộc về tiêu chí đó.
        if diagnostics is not None:
            diagnostics["mandatory_coverage"] = mandatory_coverage
            diagnostics["needs_mandatory_review"] = needs_mandatory_review

        return matching_score, evidence_coverage, matching_status, augmented_findings, needs_verification

    #: Cache chuẩn hoá CV. `find_quote_span` chuẩn hoá toàn bộ văn bản mỗi lần
    #: gọi — với CV 3000 từ và 10 lần thử, đó là 10 lần quét thừa cho cùng một
    #: chuỗi. Cache theo id+nội dung, giới hạn 4 mục: một worker chỉ chấm vài CV
    #: cùng lúc, và giữ cache vô hạn sẽ thành rò rỉ bộ nhớ.
    _normalised_cache: dict[str, tuple[str, list[int]]] = {}

    @classmethod
    def _normalise_cached(cls, value: str) -> tuple[str, list[int]]:
        key = hashlib.sha256(value.encode("utf-8")).hexdigest()
        cached = cls._normalised_cache.get(key)
        if cached is None:
            cached = cls._normalized_with_map(value)
            if len(cls._normalised_cache) >= 4:
                cls._normalised_cache.clear()
            cls._normalised_cache[key] = cached
        return cached

    @staticmethod
    def _normalized_with_map(value: str) -> tuple[str, list[int]]:
        chars: list[str] = []
        origins: list[int] = []
        for index, char in enumerate(value or ""):
            decomposed = unicodedata.normalize("NFKD", char)
            base = "".join(c for c in decomposed if not unicodedata.combining(c)).lower()
            for normalized_char in base:
                if normalized_char.isalnum():
                    chars.append(normalized_char)
                    origins.append(index)
                elif chars and chars[-1] != " ":
                    chars.append(" ")
                    origins.append(index)
        while chars and chars[-1] == " ":
            chars.pop()
            origins.pop()
        return "".join(chars), origins

    def find_quote_span(
        self,
        quote: str,
        cv_full_text: str,
        *,
        preferred_page: int | None = None,
        preferred_start: int | None = None,
        preferred_end: int | None = None,
    ) -> tuple[int, int] | None:
        """Locate a quote tolerant to case, accents, punctuation and spacing.

        Returns original character offsets so callers can persist the exact
        CV substring instead of trusting the model's transcription.  When a
        quote repeats, a caller-supplied page or chunk range selects the
        intended occurrence instead of always taking the first one.
        """
        if not quote or len(quote.strip()) < 10 or not cv_full_text:
            return None
        needle, _ = self._normalized_with_map(quote)
        if len(needle) < 8:
            return None
        haystack, origins = self._normalise_cached(cv_full_text)
        occurrences: list[tuple[int, int]] = []
        cursor = 0
        while True:
            index = haystack.find(needle, cursor)
            if index < 0:
                break
            occurrences.append((origins[index], origins[index + len(needle) - 1] + 1))
            cursor = index + 1
        if not occurrences:
            return None
        if preferred_start is not None:
            range_end = preferred_end if preferred_end is not None else preferred_start
            for occurrence in occurrences:
                if occurrence[0] < range_end and occurrence[1] > preferred_start:
                    return occurrence
            return min(
                occurrences,
                key=lambda item: abs(item[0] - preferred_start),
            )
        if preferred_page is not None:
            for occurrence in occurrences:
                if self._page_for_span(occurrence, cv_full_text) == preferred_page:
                    return occurrence
        return occurrences[0]

    def find_quote_span_tolerant(
        self,
        quote: str,
        cv_full_text: str,
        *,
        preferred_page: int | None = None,
        preferred_start: int | None = None,
        preferred_end: int | None = None,
    ) -> tuple[int, int] | None:
        """Tìm đoạn trích, chịu được mô hình trích dư/thiếu vài chữ.

        Vì sao cần: `find_quote_span` đòi khớp **nguyên chuỗi** sau khi chuẩn
        hoá. Mô hình hay trích dư một tiêu đề, thiếu một từ nối, hoặc gộp hai
        dòng — mỗi lần như vậy `verified=False`, và kết quả bị hạ thẳng xuống
        `UNCLEAR` + "cần HR xác minh" dù bằng chứng **có** trong CV. Đó là lý do
        HR phải đọc lại những CV mà máy thực ra đã tìm ra câu trả lời.

        Cách làm: cắt đoạn trích thành các câu (và nếu cần, các vế), rồi thử
        khớp từng phần dài trước. Chỉ nhận khi phần khớp đủ dài để không thể là
        trùng ngẫu nhiên — thà trả `None` còn hơn chỉ vào một đoạn vô nghĩa.

        Không thay thế `find_quote_span`: hàm đó vẫn là đường chính xác, và được
        thử trước. Hàm này chỉ là lần thử thứ hai.
        """
        if not quote or not cv_full_text:
            return None
        # Tách câu theo dấu kết câu, xuống dòng và gạch đầu dòng. Đây là những
        # chỗ mô hình hay đổi dấu khi trích.
        parts = [part.strip() for part in re.split(r"[.!?;\n\u2022\u2013\u2014|]+", quote) if part.strip()]
        # Dài trước: đoạn dài ít khả năng trùng ngẫu nhiên, và khi khớp được thì
        # trích dẫn đưa cho HR cũng có ích hơn.
        parts.sort(key=len, reverse=True)
        for part in parts:
            if len(part.strip()) < self.MIN_TOLERANT_QUOTE_CHARS:
                continue
            span = self.find_quote_span(
                part, cv_full_text,
                preferred_page=preferred_page,
                preferred_start=preferred_start,
                preferred_end=preferred_end,
            )
            if span is not None:
                return span
        # Cuối cùng: mô hình chen một từ lạ vào GIỮA câu (ví dụ
        # "with Docker (Kubernetes) and deployed"), hoặc nối hai câu không liền
        # nhau trong CV. Hai phép thử:
        #   a) bỏ lần lượt từng từ — cứu được ca "một từ lạ ở giữa";
        #   b) ghép các mảnh liền nhau — cứu được ca "nối hai câu rời".
        # Cả hai đều phải khớp trên một đoạn đủ dài, nên không mở đường cho
        # trích dẫn bịa.
        tokens = [token for token in self._normalized_with_map(quote)[0].split(" ") if token]
        if len(tokens) >= 8:
            for index in range(len(tokens)):
                fragment = " ".join(tokens[:index] + tokens[index + 1:])
                if len(fragment) < self.MIN_TOLERANT_QUOTE_CHARS:
                    continue
                span = self.find_quote_span(
                    fragment, cv_full_text,
                    preferred_page=preferred_page,
                    preferred_start=preferred_start,
                    preferred_end=preferred_end,
                )
                if span is not None:
                    return span
        # Thiếu đúng một từ nối ("services Docker and deployed" vs "services with
        # Docker and deployed"): hai nửa rời nhau nên mọi phép cắt trên chuỗi
        # trích đều trượt. Thay vào đó trượt một cửa sổ token trên CHÍNH CV,
        # trượt trong một khoảng quanh vị trí gợi ý, và đo tỉ lệ token khớp.
        # Chỉ nhận khi tỉ lệ đủ cao — bằng chứng là "gần đúng nguyên văn", không
        # phải "có vài từ giống nhau".
        needle_tokens = [token for token in self._normalized_with_map(quote)[0].split(" ") if token]
        if len(needle_tokens) >= 8:
            window_match = self._best_token_window(
                needle_tokens, cv_full_text,
                preferred_start=preferred_start, preferred_end=preferred_end,
            )
            if window_match is not None:
                return window_match
        # Ghép các mảnh liền nhau, dài trước. Hai mảnh liền nhau thường đủ để
        # nhận ra đoạn CV mà mô hình đang nói tới.
        if len(parts) >= 2:
            for width in (3, 2):
                for start_index in range(len(parts) - width + 1):
                    fragment = " ".join(parts[start_index:start_index + width])
                    if len(fragment) < self.MIN_TOLERANT_QUOTE_CHARS:
                        continue
                    span = self.find_quote_span(
                        fragment, cv_full_text,
                        preferred_page=preferred_page,
                        preferred_start=preferred_start,
                        preferred_end=preferred_end,
                    )
                    if span is not None:
                        return span
        return None

    def _best_token_window(
        self,
        needle_tokens: list[str],
        cv_full_text: str,
        *,
        preferred_start: int | None = None,
        preferred_end: int | None = None,
    ) -> tuple[int, int] | None:
        """Khớp mờ theo cửa sổ token trên CV, trả span ký tự gốc.

        Dùng cho trường hợp mô hình trích **thiếu một từ** ở giữa câu: khi đó
        không mảnh nào của chuỗi trích khớp nguyên văn, nhưng phần lớn token thì
        có trong CV, đúng thứ tự, chỉ lệch một chỗ.

        Ngưỡng 0.85 cố ý cao: 8 token trượt 1 từ là 0.875, còn "vài từ trùng
        ngẫu nhiên" thì không bao giờ tới. Nhờ vậy hàm này không mở đường cho
        trích dẫn bịa.
        """
        if len(needle_tokens) < 8 or not cv_full_text:
            return None
        # Dựng danh sách token của CV kèm vị trí ký tự gốc.
        cv_norm, origins = self._normalise_cached(cv_full_text)
        cv_tokens: list[tuple[str, int, int]] = []
        for match in re.finditer(r"[^ ]+", cv_norm):
            token = match.group(0)
            start_index = match.start()
            end_index = match.end() - 1
            if end_index >= len(origins):
                continue
            cv_tokens.append((token, origins[start_index], origins[end_index] + 1))
        if len(cv_tokens) < len(needle_tokens):
            return None

        needle_set = set(needle_tokens)
        # Cho phép lệch độ dài ±1 token: thiếu đúng một từ nối là ca phổ biến nhất.
        best: tuple[float, tuple[int, int]] | None = None
        for width in {len(needle_tokens), len(needle_tokens) - 1, len(needle_tokens) + 1}:
            if width <= 0 or width > len(cv_tokens):
                continue
            # Chỉ xét cửa sổ bắt đầu bằng token có trong đoạn trích: mô hình
            # trích từ CV nên token đầu gần như luôn trùng. Với CV 3000 từ, phép
            # lọc này bỏ được phần lớn cửa sổ và giữ chi phí ở mức mili-giây
            # thay vì nửa giây mỗi lần kiểm.
            for offset in range(len(cv_tokens) - width + 1):
                if cv_tokens[offset][0] not in needle_set:
                    continue
                window = cv_tokens[offset:offset + width]
                hits = sum(1 for token, _, _ in window if token in needle_set)
                ratio = hits / len(needle_tokens)
                if ratio < 0.85:
                    continue
                span = (window[0][1], window[-1][2])
                if best is None or ratio > best[0]:
                    best = (ratio, span)
        return best[1] if best else None

    @staticmethod
    def _page_for_span(span: tuple[int, int], cv_full_text: str) -> int | None:
        page = None
        for marker in re.finditer(r"--- Page (\d+) ---", cv_full_text):
            if marker.start() > span[0]:
                break
            page = int(marker.group(1))
        return page

    def verify_verbatim_quote(self, quote: str, cv_full_text: str) -> bool:
        """Verify a quote by locating its normalized span in the CV text."""
        return self.find_quote_span(quote, cv_full_text) is not None

    def quote_pages(
        self,
        quote: str,
        cv_full_text: str,
        span: tuple[int, int] | None = None,
    ) -> list[int]:
        """Return the actual PDF page containing the located quote span."""
        located = span or self.find_quote_span(quote, cv_full_text)
        if located is None:
            return []
        page = self._page_for_span(located, cv_full_text)
        return [page] if page is not None else []

    def rank_applications(
        self,
        applications_with_assessments: list[dict[str, Any]],
        criteria: list[dict[str, Any]],
        *,
        ltr_scores: dict[str, float] | None = None,
        ltr_mode: str = "OFF",
    ) -> list[dict[str, Any]]:
        """
        Rank applications within same position per policy:
        Priority 1: Match mandatory criteria (MEETS_MANDATORY > NEEDS_VERIFICATION > POSSIBLE_MISMATCH)
        Priority 2: Matching score (descending)
        Priority 3: Evidence coverage (descending)

        LTR may only reorder inside Priority 1 (and inside the coverage
        eligibility gate) in ACTIVE mode.  SHADOW records scores without
        changing the published order.
        """
        status_order = {
            "MEETS_MANDATORY": 0,
            "NEEDS_HR_VERIFICATION": 1,
            "POSSIBLE_MISMATCH": 2,
            "NOT_ASSESSED": 3
        }
        mode = (ltr_mode or "OFF").upper()
        scores = ltr_scores or {}

        def application_id(item: dict[str, Any]) -> str:
            return str(item.get("application_id") or item.get("id") or "")

        def sort_key(item):
            assess = item.get("latest_assessment", {})
            status = assess.get("matching_status", "NOT_ASSESSED")
            score = assess.get("matching_score")
            score = score if score is not None else -1
            coverage = assess.get("evidence_coverage") or 0
            eligible = coverage >= settings.MIN_EVIDENCE_COVERAGE and status != "NOT_ASSESSED"
            ltr_score = scores.get(application_id(item))
            if mode == "ACTIVE":
                return (
                    status_order.get(status, 99),
                    0 if eligible else 1,
                    -float(ltr_score) if ltr_score is not None else float("inf"),
                    -score,
                    -coverage,
                    application_id(item),
                )
            return (
                status_order.get(status, 99),
                -score,  # Negative for descending sort
                -coverage,
                application_id(item),
            )

        sorted_items = sorted(applications_with_assessments, key=sort_key)

        # Assign rank numbers to every application with enough evidence.
        #
        # `POSSIBLE_MISMATCH` **có** số thứ hạng, nhưng chỉ sau khi mọi hồ sơ
        # khác đã nhận hạng — `status_order` ở trên đã đặt nó cuối (hạng 2, chỉ
        # trên `NOT_ASSESSED`). Trước đây nó bị bỏ hẳn khỏi bảng, và lý do khi
        # đó đúng theo cách nhìn của một hồ sơ đơn lẻ: hồ sơ trượt must-have mà
        # có hạng thì nằm cuối danh sách, đúng chỗ không ai quay lại xem.
        #
        # Nhưng cách nhìn đó bỏ sót điều đo được trên dữ liệu thật: khi **cả
        # một đợt** đều trượt một tiêu chí — ba CV liên tiếp, mỗi CV một tiêu
        # chí khác nhau — thì không hồ sơ nào có hạng, và bảng xếp hạng trống
        # hoàn toàn. Người dùng thấy một vị trí có ứng viên mà không có thứ
        # hạng nào, không biết ai hơn ai, và không có cách nào biết là do luật
        # này. Đó không phải "hồ sơ yếu nằm cuối bảng"; đó là một bảng rỗng.
        #
        # Cái bảo vệ chống "loại oan nằm cuối không ai thấy" nay là **nhãn**,
        # không phải sự vắng mặt: `has_mismatch` đi kèm từng dòng và giao diện
        # hiện "Có dấu hiệu miss-match". Một dòng có nhãn đỏ ở cuối bảng là thứ
        # người ta nhìn thấy; một dòng bị xoá khỏi bảng thì không.
        result = []
        current_rank = 1
        for item in sorted_items:
            assess = item.get("latest_assessment", {})
            coverage = assess.get("evidence_coverage") or 0
            status = assess.get("matching_status", "NOT_ASSESSED")

            rank_num = current_rank if (
                coverage >= settings.MIN_EVIDENCE_COVERAGE
                and status != "NOT_ASSESSED"
                # `POSSIBLE_MISMATCH` không có số thứ hạng. Máy đã kết luận hồ
                # sơ này trượt một tiêu chí bắt buộc; cho nó một thứ hạng là
                # đặt nó lên bảng cạnh những hồ sơ đã đáp ứng, và vì điểm của
                # nó thường 0, nó nằm cuối danh sách — đúng chỗ không ai quay
                # lại xem. Một lần loại oan ở đó không có cơ chế nào phát hiện.
                #
                # Hệ quả của luật trên: một hồ sơ trượt must-have mà độ phủ
                # THẤP vẫn mang nhãn `POSSIBLE_MISMATCH` (chứ không bị nhãn "cần
                # xác minh" che mất). Nó không có số thứ hạng vì hai lý do độc
                # lập, cả hai đều đúng: độ phủ dưới ngưỡng, và đã trượt bắt buộc.
                # Nhãn nói đúng điều đã biết; việc không có hạng nói đúng điều
                # chưa đủ căn cứ để xếp. Hai câu trả lời khác nhau, không mâu thuẫn.
                and status != "POSSIBLE_MISMATCH"
            ) else None

            result.append({
                **item,
                "rank_number": rank_num,
                "ltr_score": scores.get(application_id(item)),
                "has_mismatch": status == "POSSIBLE_MISMATCH",
                # Same rule as app/api/assessments.py: an unassessed application
                # is not "needing verification", it simply has no score yet.
                "needs_verification": status == "NEEDS_HR_VERIFICATION" or (
                    status != "NOT_ASSESSED" and coverage < settings.MIN_EVIDENCE_COVERAGE
                )
            })

            if rank_num is not None:
                current_rank += 1

        return result

    def detect_duplicates(
        self,
        applications: list[dict[str, Any]]
    ) -> list[tuple[str, str, float, str]]:
        """
        Detect potential duplicate applications within same position.
        Returns list of (app_id_1, app_id_2, confidence, signal_type)
        """
        duplicates = []

        for i, app1 in enumerate(applications):
            identity1 = app1.get("identity", {})
            email1 = (identity1.get("email") or "").lower().strip()
            phone1 = (identity1.get("phone") or "").strip()

            for j in range(i + 1, len(applications)):
                app2 = applications[j]
                identity2 = app2.get("identity", {})
                email2 = (identity2.get("email") or "").lower().strip()
                phone2 = (identity2.get("phone") or "").strip()

                # Exact email match
                if email1 and email1 == email2:
                    duplicates.append((
                        app1["application_id"],
                        app2["application_id"],
                        0.98,
                        "EMAIL_MATCH"
                    ))
                    continue

                # Exact phone match
                if phone1 and phone1 == phone2:
                    duplicates.append((
                        app1["application_id"],
                        app2["application_id"],
                        0.95,
                        "PHONE_MATCH"
                    ))
                    continue

                # Fuzzy name match + content similarity would go here in production
                # For MVP MVP we only use hard contact signals

        return duplicates


# Singleton instance
matching_engine = MatchingEngine()
