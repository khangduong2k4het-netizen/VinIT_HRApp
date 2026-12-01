'use client';

import { useI18n } from '@/i18n/I18nProvider';
import { extractDocxBlocks, type DocxBlock } from '@/lib/docxText';
import { localizeServerMessage } from '@/i18n/serverMessages';
import InterviewPanel from '@/components/positions/InterviewPanel';

import * as React from 'react';
import {
  Box,
  Typography,
  Button,
  Card,
  CardContent,
  Grid,
  CircularProgress,
  Alert,
  Divider,
  Paper,
  Chip,
  IconButton,
  Tooltip,
  Dialog,
  DialogTitle,
  DialogContent,
  DialogActions,
  TextField,
  MenuItem,
  Select,
  InputLabel,
  FormControl,
  Checkbox,
  FormControlLabel,
  Accordion,
  AccordionSummary,
  AccordionDetails,
} from '@mui/material';
import ArrowBackIcon from '@mui/icons-material/ArrowBack';
import GetAppIcon from '@mui/icons-material/GetApp';
import NavigateNextIcon from '@mui/icons-material/NavigateNext';
import NavigateBeforeIcon from '@mui/icons-material/NavigateBefore';
import ExpandMoreIcon from '@mui/icons-material/ExpandMore';
import ReplayIcon from '@mui/icons-material/Replay';
import CheckCircleOutlineIcon from '@mui/icons-material/CheckCircleOutline';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import { applicationsApi, assessmentsApi, criteriaApi, listAllApplications, operationsApi } from '@/lib/api';
import { getCachedUser, subscribeCurrentUser } from '@/lib/meCache';
import { recordUxEvent } from '@/lib/uxMetrics';
import { runWhenIdle } from '@/lib/idle';
import { prefetchApplication, takePrefetchedApplication } from '@/lib/profilePrefetch';
import { getApprovedRubric } from '@/lib/rubricCache';
import { isTypingTarget, moveCriterionIndex, nextPendingCriterionId, reviewShortcut } from '@/lib/reviewKeyboard';
import { suggestFinishStatus, type FinishSuggestionReason } from '@/lib/finishSuggestion';
import { criterionReasonCandidates, readRecentReasons, rememberReason } from '@/lib/rejectionReasons';
import ReasonSuggestions from '@/components/candidates/ReasonSuggestions';
import StatusBadge from '@/components/common/StatusBadge';
import StickyActionBar from '@/components/common/StickyActionBar';
import ActionFeedback from '@/components/common/ActionFeedback';
import CandidateProfilePanel from '@/components/candidates/CandidateProfilePanel';
import EvidenceCard from '@/components/candidates/EvidenceCard';
import CVDocumentViewer from '@/components/candidates/CVDocumentViewer';
import HRNotesPanel from '@/components/candidates/HRNotesPanel';
import {
  applicantProfileHref,
  isLowCoverage,
  filterAndSortApplicantItems,
  inScreening,
  isApplicantSort,
  normalizeApplicantQueue,
  readApplicantNavigation,
  readApplicantSearchParams,
  type ApplicantNavigationContext,
  type ApplicantQueue,
  type ApplicantSort,
} from '@/lib/applicantReview';
import type { ApplicationWithAssessment, Criterion, CriterionResult, HrCriterionReview, HrCriterionVerdictResponse, PrivateNote, RankingItem } from '@/types';
import type { CriterionVerdictPayload } from '@/components/candidates/CriterionVerdictDialog';
import { generalNotes, notesForCriterion, summarizeCriterionNotes } from '@/lib/criterionNotes';
import { APPLICATION_STATUSES, APPLICATION_TRANSITIONS, isApplicationStatus } from '@/lib/applicationStatus';
import { readApplicationCapabilities } from '@/lib/applicationCapabilities';

interface StatusEvent {
  event_id: string;
  previous_status: string | null;
  new_status: string;
  reason: string | null;
  note: string | null;
  changed_at: string;
  changed_by_name: string | null;
}

/**
 * Tải trước hồ sơ kế tiếp trong hàng đợi.
 *
 * Link trong thanh dính đã tự prefetch route khi nó nằm trong khung nhìn, nên
 * prefetch route ở đây không thêm gì đo được. Thứ thật sự chặn lần mở hồ sơ kế là
 * `GET /applications/{id}` — trang hiện spinner cho tới khi request đó xong — nên
 * component này tải trước dữ liệu, và trang hồ sơ dùng nó để vẽ ngay.
 */
/**
 * Nhãn ngắn cho màn hẹp, nhãn đầy đủ từ 600px.
 *
 * Ở 390px, "Đánh dấu sai" và "Đã xử lý xong hồ sơ này" chiếm gần trọn một hàng
 * cho mỗi nút, đẩy thanh dính cao gần nửa màn hình. Chỉ chữ hiển thị đổi — vẫn là
 * hai quyết định đó, cùng một nút, cùng một chỗ bấm.
 */
function CompactLabel({ compact, full }: { compact: string; full: string }) {
  return (
    <>
      <Box component="span" sx={{ display: { xs: 'inline', sm: 'none' } }}>{compact}</Box>
      <Box component="span" sx={{ display: { xs: 'none', sm: 'inline' } }}>{full}</Box>
    </>
  );
}

function PrefetchProfile({ applicantId, href }: { applicantId: string; href: string }) {
  const router = useRouter();
  // Hữu ích cho lần bấm `n`, nhưng không phải việc của màn hình đầu: để trình
  // duyệt rảnh rồi mới tải thay vì chen vào lúc mở hồ sơ.
  useEffect(() => runWhenIdle(() => {
    prefetchApplication(applicantId);
    // Route vẫn được gọi rõ: link có thể nằm ngoài khung nhìn (màn hình hẹp).
    router.prefetch(href);
  }), [applicantId, href, router]);
  return null;
}

export default function ApplicantDetailPage() {
  const { t, dateLocale, locale } = useI18n();
  const params = useParams();
  const router = useRouter();
  const positionId = params.id as string;
  const applicantId = params.applicantId as string;

  const [application, setApplication] = useState<ApplicationWithAssessment | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [statusDialogOpen, setStatusDialogOpen] = useState(false);
  // Bảng phím tắt (`?`): dòng gợi ý ở đầu trang chỉ đọc được một lần, còn HR cần
  // xem lại giữa lúc duyệt mà không phải rời hồ sơ.
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [newStatus, setNewStatus] = useState('');
  const [statusReason, setStatusReason] = useState('');
  // Lý do HR đã dùng cho vị trí này, đọc lại mỗi lần mở hộp thoại: lý do vừa ghi
  // ở hồ sơ trước phải có mặt ngay ở hồ sơ sau.
  const [recentReasons, setRecentReasons] = useState<string[]>([]);
  const [statusNote, setStatusNote] = useState('');
  const [statusError, setStatusError] = useState<string | null>(null);
  const [statusSubmitting, setStatusSubmitting] = useState(false);
  const [success, setSuccess] = useState(false);
  const [reprocessing, setReprocessing] = useState(false);
  const [reprocessError, setReprocessError] = useState<string | null>(null);
  const [reprocessOperationId, setReprocessOperationId] = useState<string | null>(null);
  const [reprocessNotice, setReprocessNotice] = useState(false);
  const [history, setHistory] = useState<StatusEvent[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  // Đã nạp lịch sử cho hồ sơ nào — mở/đóng accordion không gọi lại.
  const historyLoadedFor = useRef<string | null>(null);
  // Ghi chú tải một lần cho cả trang: ghi chú chung vào bảng cuối trang, ghi chú
  // theo tiêu chí vào đúng card của nó. Một nguồn, không hai danh sách lệch nhau.
  const [notes, setNotes] = useState<PrivateNote[]>([]);
  const [notesLoading, setNotesLoading] = useState(false);
  const [notesError, setNotesError] = useState<string | null>(null);
  // Ghi chú chỉ tải khi HR mở panel, không tải khi mở hồ sơ: hồ sơ nào cũng
  // không tốn request ghi chú cho tới khi có người thật sự đọc chúng.
  const [notesRequested, setNotesRequested] = useState(false);
  const [currentUserId, setCurrentUserId] = useState<string | null>(null);
  const [claiming, setClaiming] = useState(false);
  const [selectedPage, setSelectedPage] = useState(1);
  const [selectedEvidenceId, setSelectedEvidenceId] = useState<string | null>(null);
  // Tiêu chí đang chọn cho bàn phím (j/k). Tách khỏi `selectedEvidenceId` — cái đó
  // là tiêu chí vừa được bấm xem trong CV, không phải con trỏ làm việc.
  const [activeCriterionId, setActiveCriterionId] = useState<string | null>(null);
  const [rejectRequest, setRejectRequest] = useState<{ criterionId: string; token: number } | null>(null);
  const [shareContext, setShareContext] = useState('');
  const [navigationContext, setNavigationContext] = useState<ApplicantNavigationContext | null>(null);
  // Prev/next used to exist only when sessionStorage still held the list, so a
  // link opened in a new tab or sent to a colleague silently lost them. The URL
  // already carries queue/sort/q, so rebuild the same filtered list from it.
  const [urlQueue, setUrlQueue] = useState<string[] | null>(null);
  const urlQueueFor = useRef('');
  const [cvUrl, setCvUrl] = useState<string | null>(null);
  const [cvError, setCvError] = useState<string | null>(null);
  // DOCX is not something a browser can render, so the fetched file is read into
  // paragraphs here instead of asking the backend for a converted copy.
  const [cvDocx, setCvDocx] = useState<DocxBlock[] | null>(null);
  const [cvDocxError, setCvDocxError] = useState<string | null>(null);
  const [cvDownloading, setCvDownloading] = useState(false);
  // The CV is the heaviest and most sensitive asset on this page. Load it only
  // when the reviewer asks for it; the assessment evidence is readable without it.
  const [cvRequested, setCvRequested] = useState(false);
  const [cvLoading, setCvLoading] = useState(false);
  // "Đã xử lý xong hồ sơ này": ghi nhận xác minh + (tuỳ chọn) đổi trạng thái +
  // chuyển hồ sơ kế tiếp, gộp trong một hành động thay vì ba lần bấm rời nhau.
  const [finishOpen, setFinishOpen] = useState(false);
  const [finishStatus, setFinishStatus] = useState('');
  const [finishReason, setFinishReason] = useState('');
  const [finishNote, setFinishNote] = useState('');
  const [finishAdvance, setFinishAdvance] = useState(true);
  const [finishing, setFinishing] = useState(false);
  const [finishError, setFinishError] = useState<string | null>(null);
  const [completedNotice, setCompletedNotice] = useState(false);
  const blobUrl = useRef<string | null>(null);
  const requestId = useRef(0);

  const loadData = useCallback(async (initial = false) => {
    const currentRequest = ++requestId.current;
    const applyLoaded = (data: Awaited<ReturnType<typeof applicationsApi.getById>>['data']) => {
      if (data.position_id !== positionId) throw new Error(t("Hồ sơ không thuộc vị trí này"));
      setApplication(data);
      setError(null);
      const loadedCaps = readApplicationCapabilities(data);
      // Lịch sử trạng thái nằm trong một accordion đang đóng: tải khi HR mở nó
      // (xem `loadStatusHistory`) thay vì bắt mọi lần mở hồ sơ trả giá cho một
      // khối chưa ai đọc.
      if (!loadedCaps.viewStatusHistory) { setHistory([]); setHistoryError(null); setHistoryLoading(false); }
      if (!loadedCaps.viewCv) {
        // Losing CV permission must drop any copy already held in memory.
        if (blobUrl.current) { URL.revokeObjectURL(blobUrl.current); blobUrl.current = null; }
        setCvUrl(null); setCvError(null); setCvRequested(false);
      }
    };
    try {
      if (initial) {
        // Dữ liệu hồ sơ đã được trang trước tải trước (xem `PrefetchProfile`):
        // vẽ ngay bằng nó thay vì spinner.
        const prefetched = takePrefetchedApplication(applicantId);
        if (prefetched && prefetched.data.position_id === positionId) {
          applyLoaded(prefetched.data);
          setLoading(false);
          // Bản vừa tải trước xong trong vài giây: đọc lại API ngay sau đó chỉ
          // lặp lại đúng dữ liệu vừa thấy, nên bỏ lần xác nhận ấy — mỗi lần mở
          // hồ sơ kế chỉ còn một request hồ sơ thay vì hai. Bản cũ hơn cửa sổ
          // đó thì vẫn đọc lại bên dưới, vẫn vẽ ngay bằng bản tải trước.
          if (prefetched.fresh) return;
        } else {
          setLoading(true);
        }
      }
      const res = await applicationsApi.getById(applicantId);
      if (currentRequest !== requestId.current) return;
      applyLoaded(res.data);
    } catch (err: any) {
      if (currentRequest === requestId.current) {
        if (err.response?.status === 403 || err.response?.status === 404) setApplication(null);
        setError(err.response?.data?.detail || t("Không thể tải thông tin hồ sơ"));
      }
    } finally { if (currentRequest === requestId.current) setLoading(false); }
  }, [applicantId, positionId, t]);

  useEffect(() => {
    loadData(true);
    return () => { requestId.current += 1; if (blobUrl.current) { URL.revokeObjectURL(blobUrl.current); blobUrl.current = null; } };
  }, [loadData]);

  const loadStatusHistory = useCallback(async () => {
    if (historyLoadedFor.current === applicantId) return;
    historyLoadedFor.current = applicantId;
    setHistoryLoading(true);
    setHistoryError(null);
    try {
      const events = await applicationsApi.getStatusEvents(applicantId);
      setHistory(events.data || []);
    } catch (err: any) {
      historyLoadedFor.current = null;
      setHistoryError(err.response?.data?.detail || t("Không thể tải lịch sử trạng thái."));
    } finally {
      setHistoryLoading(false);
    }
  }, [applicantId, t]);

  // The rubric itself, so the reviewer can check "what did this criterion
  // actually ask for" without leaving the profile. Keyed by criterion_id; the
  // assessment response only carries the name, outcome and quote, not the
  // requirement the candidate was measured against. Rubric thuộc vị trí chứ
  // không thuộc hồ sơ, nên nó được dùng chung giữa các lần bấm `n` trong cùng
  // vị trí thay vì gọi lại y hệt mỗi lần mở hồ sơ (xem `lib/rubricCache.ts`).
  const [criteriaById, setCriteriaById] = useState<Record<string, Criterion>>({});

  useEffect(() => {
    let cancelled = false;
    getApprovedRubric(positionId)
      .then(criteria => {
        if (cancelled) return;
        const next: Record<string, Criterion> = {};
        criteria.forEach(item => { next[item.criterion_id] = item; });
        setCriteriaById(next);
      })
      .catch(() => { if (!cancelled) setCriteriaById({}); });
    return () => { cancelled = true; };
  }, [positionId]);

  const [urlContext, setUrlContext] = useState<{ queue: string; sort: string; search: string; fromList: boolean }>({ queue: '', sort: '', search: '', fromList: false });

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const fromUrl = readApplicantSearchParams(window.location.search);
    // Links from the ranking page now carry the context, so a profile opened in a
    // new tab (no sessionStorage) can still rebuild the filtered list.
    setUrlContext({
      queue: fromUrl.queue || '',
      sort: fromUrl.sort || '',
      search: fromUrl.search,
      fromList: Boolean(fromUrl.queue || fromUrl.sort || fromUrl.search || params.get('from') === 'list'),
    });
    const storedNavigation = readApplicantNavigation(positionId);
    setNavigationContext(storedNavigation);
    setUrlQueue(null);
    const queueParam = normalizeApplicantQueue(params.get('queue'));
    const sortParam = isApplicantSort(params.get('sort')) ? (params.get('sort') as ApplicantSort) : 'RANK';
    if (queueParam || sortParam !== 'RANK' || params.get('q')) {
      const contextKey = `${positionId}:${queueParam || 'ALL'}:${sortParam}:${params.get('q') || ''}`;
      urlQueueFor.current = contextKey;
      // Danh sách vừa mở hồ sơ để lại đúng thứ tự id trong sessionStorage, nên
      // prev/next và bộ đếm "hồ sơ k/n" không cần gọi lại ranking + cả danh sách
      // ứng viên. Chỉ deep link lạnh mới phải dựng lại, và lần đó chạy khi trình
      // duyệt rảnh thay vì tranh với hồ sơ đang mở.
      const storedOrder = storedNavigation
        && storedNavigation.queue === (queueParam || 'ALL')
        && storedNavigation.sort === sortParam
        && storedNavigation.search === (params.get('q') || '')
        && storedNavigation.applicationIds.includes(applicantId)
        ? storedNavigation.applicationIds
        : null;
      if (storedOrder) setUrlQueue(storedOrder);
      else Promise.all([assessmentsApi.getLatestRanking(positionId), listAllApplications(positionId)])
        .then(([rankRes, appsRes]) => {
          if (urlQueueFor.current !== contextKey) return;
          const appMap = new Map<string, any>();
          (appsRes || []).forEach((a: any) => appMap.set(a.application_id, a));
          const merged: RankingItem[] = (rankRes.data || [])
            .filter((r: RankingItem) => inScreening(appMap.get(r.application_id)?.application_status))
            .map((r: RankingItem) => ({ ...r, application_status: appMap.get(r.application_id)?.application_status }));
          const known = new Set(merged.map(item => item.application_id));
          (appsRes || []).forEach((a: any) => {
            if (known.has(a.application_id) || !inScreening(a.application_status)) return;
            const identity = a.identity;
            let name = t("Chưa trích xuất tên");
            if (Array.isArray(identity) && identity[0]) name = identity[0].display_name || name;
            else if (identity && typeof identity === 'object') name = identity.display_name || name;
            merged.push({
              application_id: a.application_id,
              candidate_name: name,
              rank_number: null,
              matching_status: 'NOT_ASSESSED',
              matching_score: null,
              evidence_coverage: null,
              needs_verification: false,
              has_mismatch: false,
              application_status: a.application_status,
            } as RankingItem);
          });
          setUrlQueue(filterAndSortApplicantItems(merged, queueParam || 'ALL', params.get('q') || '', sortParam)
            .map(item => item.application_id));
        })
        .catch(() => { if (urlQueueFor.current === contextKey) setUrlQueue(null); });
    }
    setShareContext(params.get('share') || '');
    // Arriving from "Đã xử lý xong": say so once, then drop the flag from the URL
    // so a refresh does not repeat a message about a different profile.
    if (params.get('completed') === '1') {
      setCompletedNotice(true);
      params.delete('completed');
      const rest = params.toString();
      window.history.replaceState(null, '', `${window.location.pathname}${rest ? `?${rest}` : ''}`);
    }
    setSelectedEvidenceId(null);
    setSelectedPage(1);
  }, [positionId, applicantId, t]);

  useEffect(() => {
    // Moving to another profile must not show the previous candidate's CV.
    if (blobUrl.current) { URL.revokeObjectURL(blobUrl.current); blobUrl.current = null; }
    setCvUrl(null); setCvError(null); setCvRequested(false); setCvLoading(false);
    setCvDocx(null); setCvDocxError(null);
  }, [applicantId]);

  useEffect(() => {
    if (statusDialogOpen || finishOpen) setRecentReasons(readRecentReasons(positionId));
  }, [statusDialogOpen, finishOpen, positionId]);

  useEffect(() => {
    // Chỉ để hiển thị "người phụ trách" và nút nhận hồ sơ. Khung trang đã tải
    // danh tính rồi (`lib/meCache.ts`), nên đọc bản đó; hỏi lại ở đây nghĩa là
    // mỗi hồ sơ mở ra (trang được gắn lại theo `applicantId`) một `auth/me`
    // thừa, và nó chỉ được che đi khi bản dùng chung 30 giây còn hiệu lực.
    const apply = (me: { user_id?: string }) => setCurrentUserId(me.user_id || null);
    const cached = getCachedUser();
    if (cached) { apply(cached); return; }
    return subscribeCurrentUser(apply);
  }, []);

  // Quyền ghi chú là một boolean, không phải cả object hồ sơ: phụ thuộc vào object
  // khiến mọi thay đổi nhỏ (một lần xác minh) kéo theo một lần tải lại ghi chú.
  const mayManageNotes = application ? readApplicationCapabilities(application).manageHrNotes : false;
  // Ghi chú là thông tin phụ, chỉ nằm trong panel ở cuối trang: nạp đúng một
  // lần khi HR mở panel đó. Trước đây trang tự nạp sau 600 ms ở lại hồ sơ, nên
  // mỗi hồ sơ HR dừng lại tốn một `GET .../private-notes` (và hồ sơ lướt qua
  // từng tốn thêm một request bị huỷ). Nay lướt hay dừng đều không tốn request
  // nào; chỉ panel mở ra mới hỏi.
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    if (!mayManageNotes) { setNotes([]); setNotesLoading(false); return () => controller.abort(); }
    if (!notesRequested) return () => controller.abort();
    // Đổi hồ sơ là cắt request đang bay: cờ `cancelled` chỉ bỏ qua câu trả lời,
    // còn request vẫn chạy hết trên mạng cho một màn hình đã đổi.
    setNotesError(null);
    setNotesLoading(true);
    applicationsApi.getPrivateNotes(applicantId, controller.signal)
      .then(response => { if (!cancelled) { setNotes(response.data || []); setNotesError(null); } })
      .catch((err: any) => {
        // Bị huỷ vì đã rời hồ sơ: không phải lỗi để báo cho HR.
        if (!cancelled && err?.code !== 'ERR_CANCELED') setNotesError(err.response?.data?.detail || t("Không thể tải ghi chú nội bộ."));
      })
      .finally(() => { if (!cancelled) setNotesLoading(false); });
    return () => { cancelled = true; controller.abort(); };
  }, [applicantId, mayManageNotes, notesRequested, t]);

  const addNote = useCallback(async (content: string, criterionId?: string) => {
    await applicationsApi.addPrivateNote(applicantId, content, criterionId);
    // Ghi xong mà HR đã sang hồ sơ khác: không tải lại ghi chú của hồ sơ vừa
    // rời (kết quả cũng không được hiện ở hồ sơ mới).
    if (!window.location.pathname.includes(`/applicants/${applicantId}`)) return;
    const response = await applicationsApi.getPrivateNotes(applicantId);
    setNotes(response.data || []);
  }, [applicantId]);

  const loadCv = useCallback(async () => {
    if (cvLoading) return;
    setCvRequested(true);
    if (cvUrl) return;
    setCvLoading(true); setCvError(null);
    try {
      const currentRequest = requestId.current;
      const file = await applicationsApi.getCvBlob(applicantId);
      if (currentRequest !== requestId.current) return;
      if (blobUrl.current) URL.revokeObjectURL(blobUrl.current);
      blobUrl.current = URL.createObjectURL(file.data);
      setCvUrl(blobUrl.current);
      const document = application?.documents?.[0];
      const isPdfFile = document?.mime_type === 'application/pdf' || /\.pdf$/i.test(document?.original_filename || '');
      if (!isPdfFile) {
        // Read the text of the .docx already in memory. Nothing leaves the browser
        // and a format we cannot read only costs the preview, never the download.
        try {
          const bytes = file.data instanceof Blob ? await file.data.arrayBuffer() : file.data;
          const blocks = await extractDocxBlocks(bytes);
          if (currentRequest !== requestId.current) return;
          setCvDocx(blocks); setCvDocxError(null);
        } catch {
          if (currentRequest !== requestId.current) return;
          setCvDocx(null);
          setCvDocxError('Không đọc được nội dung tệp DOCX này trong trình duyệt. Hãy tải CV gốc để xem đầy đủ.');
        }
      }
    } catch {
      setCvUrl(null); setCvError(t("Không thể tải CV gốc. Vui lòng thử lại sau."));
    } finally { setCvLoading(false); }
  }, [applicantId, application?.documents, cvLoading, cvUrl, t]);

  const handleDownloadCv = async () => {
    if (cvDownloading) return;
    setCvDownloading(true);
    try {
      // A download is a separate authorized/audited request, not the preview blob.
      const file = await applicationsApi.getCvBlob(applicantId);
      const url = URL.createObjectURL(file.data);
      const link = document.createElement('a');
      link.href = url;
      link.download = application?.documents?.[0]?.original_filename || 'cv';
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      setCvError(null);
    } catch (err: any) {
      if (err.response?.status === 403 || err.response?.status === 404) {
        if (blobUrl.current) { URL.revokeObjectURL(blobUrl.current); blobUrl.current = null; }
        setCvUrl(null);
      }
      setCvError(t("Không thể tải CV gốc. Vui lòng thử lại sau."));
    } finally { setCvDownloading(false); }
  };

  // Đo tác động UX: thời gian HR thật sự ở trong hồ sơ, để biết các lượt cải tiến
  // trước có rút ngắn việc xác minh hay không. Chỉ ghi id hồ sơ + thời lượng vào
  // localStorage của máy này — không ghi tên, CV hay nội dung đánh giá.
  useEffect(() => {
    const openedAt = Date.now();
    recordUxEvent({ type: 'PROFILE_OPENED', at: openedAt, application_id: applicantId });
    // Rời hồ sơ không chỉ có một đường: bấm link trong app (React unmount) **hoặc**
    // đóng tab, dán URL, bấm Back ra khỏi app (điều hướng cả trang). Đường thứ hai
    // không chạy cleanup của React — trước đây mọi lượt rời kiểu đó mất event, nên
    // thời gian ở trong hồ sơ chỉ đếm được khi HR đi vòng trong app. `pagehide` là
    // sự kiện cuối còn ghi kịp vào localStorage; cờ `closed` để không ghi hai lần.
    let closed = false;
    const recordClosed = () => {
      if (closed) return;
      closed = true;
      const closedAt = Date.now();
      recordUxEvent({ type: 'PROFILE_CLOSED', at: closedAt, application_id: applicantId, duration_ms: closedAt - openedAt });
    };
    window.addEventListener('pagehide', recordClosed);
    return () => {
      window.removeEventListener('pagehide', recordClosed);
      recordClosed();
    };
  }, [applicantId]);

  // Phím tắt được đăng ký một lần; handler thật sống trong ref vì nó cần dữ liệu
  // của lần render hiện tại (tiêu chí đang chọn, quyền, hồ sơ kế tiếp).
  const reviewKeyHandler = useRef<(event: KeyboardEvent) => void>(() => {});
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => reviewKeyHandler.current(event);
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const [reviewSaving, setReviewSaving] = useState<string | null>(null);
  // Khoá đồng bộ cho một lần ghi. `reviewSaving` chỉ đổi sau khi React vẽ lại,
  // nên hai cú bấm sát nhau vẫn cùng đọc "chưa lưu" và cùng gửi một review —
  // mỗi review là một dòng append-only, nên đó là hai quyết định trùng trong
  // lịch sử. Ref đổi ngay trong lần gọi đầu tiên.
  const reviewSavingRef = useRef<string | null>(null);

  // Một lần xác nhận chỉ thêm đúng một review vào một tiêu chí; không có phần
  // nào khác của hồ sơ đổi theo. Tải lại cả hồ sơ (hồ sơ + lịch sử trạng thái +
  // ghi chú + panel ứng viên) tốn 7 request cho mỗi phím bấm, làm trang nhấp
  // nháy và đẩy con trỏ về chỗ cũ — đo trước khi sửa: 15 GET cho 2 tiêu chí.
  // Nay ghi thẳng bản ghi backend vừa trả về vào đúng tiêu chí đó.
  // `numbers` là độ phủ/trạng thái đã tính lại mà backend trả kèm: xác nhận bằng
  // chứng là một câu trả lời, nên nó cũng đổi tiêu đề hồ sơ. Thiếu bước này thì
  // HR xác nhận xong, thẻ tiêu chí hết việc nhưng đầu trang vẫn báo "cần xác
  // minh" và không có số thứ hạng.
  const applyReview = useCallback((
    resultId: string,
    review: HrCriterionReview,
    numbers?: { matching_score?: number | null; evidence_coverage?: number | null; matching_status?: string | null },
  ) => {
    setApplication(prev => {
      const results = prev?.latest_assessment?.criterion_results;
      if (!prev || !prev.latest_assessment || !results) return prev;
      return {
        ...prev,
        latest_assessment: {
          ...prev.latest_assessment,
          matching_score: numbers?.matching_score ?? prev.latest_assessment.matching_score,
          evidence_coverage: numbers?.evidence_coverage ?? prev.latest_assessment.evidence_coverage,
          matching_status: numbers?.matching_status ?? prev.latest_assessment.matching_status,
          criterion_results: results.map(result => (result.result_id === resultId
            ? {
                ...result,
                // Backend hạ cờ khi HR xác nhận; gương lại ngay để thẻ không mời
                // xác minh lại việc vừa xong.
                requires_verification: review.decision === 'CONFIRMED' ? false : result.requires_verification,
                hr_reviews: [review, ...(result.hr_reviews || [])],
              }
            : result)),
        },
      };
    });
  }, []);

  // Con trỏ bàn phím và khung CV đi cùng nhau: đọc trích dẫn của tiêu chí nào thì
  // CV mở đúng trang của tiêu chí đó. CV vẫn chỉ tải khi HR yêu cầu (xem
  // `cvRequested`); đã mở rồi thì nó theo con trỏ thay vì đứng ở trang cũ.
  const focusCriterion = (result?: CriterionResult) => {
    if (!result) return;
    setActiveCriterionId(result.criterion_id);
    const page = result.evidence?.[0]?.page_number || result.page_number || null;
    if (page && cvRequested) {
      setSelectedEvidenceId(result.criterion_id);
      jumpToPage(page);
    }
    // Chờ một nhịp để thẻ mới được vẽ rồi mới cuộn tới nó.
    window.requestAnimationFrame(() => {
      document.getElementById(`criterion-${result.criterion_id}`)?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    });
  };

  // Ghi nhận xác minh không phải hành động tuyển dụng: không bao giờ đổi
  // application_status. Xác nhận xong thì con trỏ nhảy sang tiêu chí còn chờ kế
  // tiếp, nên HR bấm `1` liên tiếp thay vì tự dò tiêu chí bằng j/k.
  const handleReview = async (resultId: string, decision: 'CONFIRMED' | 'REJECTED', comment?: string) => {
    // Đang lưu thì cú bấm thứ hai (phím `1` hay nút) là cùng một quyết định,
    // không phải quyết định mới — bỏ qua thay vì ghi thêm một dòng nữa.
    if (reviewSavingRef.current !== null) return;
    reviewSavingRef.current = resultId;
    setReviewSaving(resultId);
    try {
      const response = await assessmentsApi.reviewCriterionResult(resultId, decision, comment);
      applyReview(resultId, response.data, response.data);
      if (decision === 'CONFIRMED') {
        const reviewed = criteriaResults.find(result => result.result_id === resultId);
        const nextCriterionId = reviewed ? nextPendingCriterionId(criteriaResults, reviewed.criterion_id) : null;
        if (nextCriterionId) focusCriterion(criteriaResults.find(result => result.criterion_id === nextCriterionId));
      }
    } finally {
      reviewSavingRef.current = null;
      setReviewSaving(null);
    }
  };

  // HR's decision about the outcome itself — the path that changes the score.
  //
  // The response already carries the recomputed score, coverage and status for
  // the whole application, so the header updates from the same payload. Reloading
  // the profile would cost seven requests and lose the reviewer's scroll position
  // for a change that fits in one response.
/**
 * Điểm hiển thị cho một kết luận, khớp SCORE_MAP của backend
 * (STRONG_MATCH=100, MATCH=80, NO_MATCH=0, UNCLEAR=không có điểm).
 *
 * Lặp lại bảng ánh xạ ở đây là chấp nhận có chủ ý: con số này chỉ dùng để vẽ
 * ngay sau khi lưu; lần tải lại kế tiếp sẽ lấy điểm thật từ server. Nếu lệch,
 * sai lệch tồn tại vài giây thay vì vĩnh viễn.
 */
function scoreForOutcome(outcome: string): number | null {
  if (outcome === 'STRONG_MATCH') return 100;
  if (outcome === 'MATCH') return 80;
  if (outcome === 'NO_MATCH') return 0;
  return null;
}

  const handleVerdict = async (resultId: string, payload: CriterionVerdictPayload) => {
    const response = await assessmentsApi.submitCriterionVerdict(resultId, {
      decided_outcome: payload.decidedOutcome,
      comment: payload.comment,
      evidence_quote: payload.evidenceQuote,
      evidence_page: payload.evidencePage,
    });
    const verdict = response.data as HrCriterionVerdictResponse;
    setApplication(prev => {
      if (!prev?.latest_assessment) return prev;
      const results = prev.latest_assessment.criterion_results || [];
      return {
        ...prev,
        latest_assessment: {
          ...prev.latest_assessment,
          matching_score: verdict.matching_score ?? prev.latest_assessment.matching_score,
          evidence_coverage: verdict.evidence_coverage ?? prev.latest_assessment.evidence_coverage,
          matching_status: verdict.matching_status ?? prev.latest_assessment.matching_status,
          criterion_results: results.map(result => {
            if (result.result_id !== resultId) return result;
            const next = {
              ...result,
              // The outcome the reviewer just chose. Without this the card would
              // still show the machine's label next to the reviewer's reason,
              // which reads as the save having failed.
              outcome: verdict.decided_outcome as CriterionResult['outcome'],
              score: scoreForOutcome(verdict.decided_outcome),
              requires_verification: false,
              decision_source: 'HR' as const,
              hr_verdict: {
                decided_outcome: verdict.decided_outcome,
                machine_outcome: verdict.machine_outcome,
                direction: verdict.direction,
                comment: verdict.comment ?? null,
                reviewer_name: verdict.reviewer_name ?? null,
                created_at: verdict.created_at,
              },
            };
            return next;
          }),
        },
      };
    });
  };

  const handleStatusUpdate = async () => {
    if (!newStatus || statusSubmitting) return;
    const rejected = newStatus.startsWith('REJECTED');
    if (rejected && !statusReason.trim()) { setStatusError(t("Vui lòng nhập lý do loại hồ sơ.")); return; }
    try {
      setStatusSubmitting(true); setStatusError(null);
      await applicationsApi.updateStatus(applicantId, newStatus, statusReason.trim() || undefined, statusNote.trim() || undefined);
      if (rejected) setRecentReasons(rememberReason(positionId, statusReason));
      setStatusDialogOpen(false); setSuccess(true);
      await loadData();
    } catch (err: any) {
      setStatusError(err.response?.data?.detail || t("Cập nhật trạng thái không thành công"));
    } finally { setStatusSubmitting(false); }
  };

  const handleAssignment = async () => {
    if (!currentUserId || claiming) return;
    const mineAlready = application?.assigned_to === currentUserId;
    try {
      setClaiming(true);
      await applicationsApi.assign(applicantId, mineAlready ? null : currentUserId);
      await loadData();
    } catch (err: any) {
      setError(err.response?.data?.detail || t("Không thể cập nhật người phụ trách."));
    } finally {
      setClaiming(false);
    }
  };

  const handleReprocess = async () => {
    if (reprocessing) return;
    try {
      setReprocessing(true);
      setReprocessError(null);
      const res = await applicationsApi.reprocess(applicantId);
      setReprocessOperationId(res.data.operation_id);
      setReprocessNotice(true);
    } catch (err: any) {
      setReprocessError(err.response?.data?.detail || t("Không thể đưa CV vào hàng đợi xử lý lại."));
      setReprocessing(false);
    }
  };

  useEffect(() => {
    if (!reprocessOperationId) return;
    const timer = setInterval(async () => {
      try {
        const res = await operationsApi.getStatus(reprocessOperationId);
        if (res.data.status === 'COMPLETED') {
          setReprocessOperationId(null);
          setReprocessing(false);
          await loadData();
        } else if (res.data.status === 'FAILED') {
          setReprocessOperationId(null);
          setReprocessing(false);
          setReprocessError(t("Không thể xử lý lại CV. Vui lòng kiểm tra và thử lại sau."));
        }
      } catch {
        // Keep polling; a transient status read must not cancel the job.
      }
    }, 3000);
    return () => clearInterval(timer);
  }, [reprocessOperationId, loadData, t]);

  // Pages that were asked for while the CV was still downloading. Without this a
  // reviewer who clicks a citation lands on whatever page the viewer happens to
  // mount with, which is exactly the wrong page.
  const pendingPage = React.useRef<number | null>(null);

  const jumpToPage = (page: number) => {
    if (page < 1) return;
    setSelectedPage(page);
    // A citation page is only meaningful against the file itself.
    const mayViewCv = application ? readApplicationCapabilities(application).viewCv : false;
    if (mayViewCv && !cvUrl) {
      pendingPage.current = page;
      void loadCv();
    }
  };

  useEffect(() => {
    if (cvUrl && pendingPage.current != null) {
      setSelectedPage(pendingPage.current);
      pendingPage.current = null;
    }
  }, [cvUrl]);

  if (loading) {
    return (
      <Box sx={{ display: 'flex', justifyContent: 'center', mt: 10 }}>
        <CircularProgress color="secondary" />
      </Box>
    );
  }

  if (!application) {
    return <Alert severity="error" action={<Button onClick={() => loadData(true)}>{t("Thử lại")}</Button>}>{t(error || "Không tìm thấy hồ sơ ứng viên")}</Alert>;
  }

  const assessment = application.latest_assessment;
  const criteriaResults = assessment?.criterion_results || [];
  // Lý do loại có sẵn từ chính hồ sơ này: tiêu chí bắt buộc chưa đạt, kèm đặc tả
  // để câu gợi ý nói đúng con số ("≥ 3 năm Python") thay vì chỉ tên tiêu chí.
  const reasonCandidates = criterionReasonCandidates(Object.values(criteriaById), criteriaResults);
  // Mọi quyền của màn hình đọc từ một object backend tính theo từng hành động,
  // nên không nút nào ở đây có thể là ngõ cụt 403.
  const caps = readApplicationCapabilities(application);
  const canViewEvidence = caps.viewEvidence;
  // How much of the verdict rests on a quote the system itself located in the
  // CV file. Shown next to the total so the number cannot be read as a certainty.
  const verifiedCriteriaCount = criteriaResults.filter((r: CriterionResult) => {
    const status = r.evidence?.[0]?.verification_status;
    return status === 'VERIFIED' || status === 'MANUAL_FIX';
  }).length;
  // Only criteria the engine flagged are HR's work. A criterion nobody flagged is
  // not "reviewed" and must not count towards the fraction.
  const flaggedCriteria = criteriaResults.filter((r: CriterionResult) => r.requires_verification);
  const pendingCriteria = flaggedCriteria.filter((r: CriterionResult) => !(r.hr_reviews && r.hr_reviews.length > 0));
  const currentStatus = isApplicationStatus(application.application_status) ? application.application_status : null;
  const nextStatuses = currentStatus ? APPLICATION_TRANSITIONS[currentStatus] : [];
  const statusLabel = currentStatus ? APPLICATION_STATUSES[currentStatus] : null;
  const selectedLabel = isApplicationStatus(newStatus) ? t(APPLICATION_STATUSES[newStatus].label) : newStatus;
  const isPdf = application.documents?.[0]?.mime_type === 'application/pdf' || /\.pdf$/i.test(application.documents?.[0]?.original_filename || '');
  // Hai quyền khác nhau: xác minh bằng chứng (đúng cổng của endpoint review) và
  // đổi trạng thái. Người chỉ có một trong hai vẫn đi hết vòng hoàn tất hồ sơ;
  // phần việc họ không có quyền thì không hiện ra. Trước đây quyền đổi trạng thái
  // cũng bật nút xác minh, nên người chỉ đổi được trạng thái nhận 403 khi bấm.
  const canVerifyCriteria = caps.reviewEvidence;
  const canUpdateStatus = caps.updateStatus;
  // Either capability is enough to work the verification loop.
  const canWorkVerification = canVerifyCriteria || canUpdateStatus;
  const canBrowseProfiles = canWorkVerification;
  const browseIds = urlQueue ?? navigationContext?.applicationIds ?? null;
  const browseTotal = browseIds?.length ?? 0;
  const navigationIndex = canBrowseProfiles && !shareContext && browseIds ? browseIds.indexOf(applicantId) : -1;
  const previousApplicantId = navigationIndex > 0 ? browseIds?.[navigationIndex - 1] : undefined;
  const nextApplicantId = browseIds && navigationIndex >= 0 && navigationIndex < browseIds.length - 1
    ? browseIds[navigationIndex + 1]
    : undefined;
  // URL context wins over stored context: it is what the reviewer actually
  // browsed, and it survives refresh, new tabs and shared links.
  const backSearch = new URLSearchParams();
  const queueForBack = urlContext.fromList ? urlContext.queue : navigationContext?.queue;
  const sortForBack = urlContext.fromList ? urlContext.sort : navigationContext?.sort;
  const searchForBack = urlContext.fromList ? urlContext.search : navigationContext?.search || '';
  if (queueForBack && queueForBack !== 'ALL') backSearch.set('queue', queueForBack);
  if (sortForBack) backSearch.set('sort', sortForBack);
  if (searchForBack.trim()) backSearch.set('q', searchForBack.trim());
  backSearch.set('restore', 'scroll');
  const backHref = shareContext ? `/shortlist/${encodeURIComponent(shareContext)}` : canBrowseProfiles
    ? `/positions/${positionId}/applicants?${backSearch.toString()}`
    : '/shortlist';
  // Keep stepping through the same filtered queue instead of dropping the
  // filter after one profile. Without context, stay on the plain profile URL.
  const keepContext = (targetId: string) => (queueForBack || urlContext.fromList
    ? applicantProfileHref(positionId, targetId, (queueForBack || 'ALL') as ApplicantQueue, (sortForBack || 'RANK') as ApplicantSort, searchForBack)
    : `/positions/${positionId}/applicants/${targetId}`);

  // Vòng xác minh bằng bàn phím: j/k chọn tiêu chí, 1 xác nhận, 2 đánh dấu sai,
  // Enter mở đúng trang CV của trích dẫn, n sang hồ sơ kế tiếp trong hàng đợi.
  // Chưa chọn gì thì con trỏ bắt đầu ở tiêu chí đầu tiên còn chờ HR.
  const explicitActiveIndex = criteriaResults.findIndex(result => result.criterion_id === activeCriterionId);
  const activeCriterionIndex = explicitActiveIndex >= 0
    ? explicitActiveIndex
    : criteriaResults.findIndex(result => result.requires_verification && !(result.hr_reviews && result.hr_reviews.length));
  const activeResult = activeCriterionIndex >= 0 ? criteriaResults[activeCriterionIndex] : undefined;
  const activePage = activeResult?.evidence?.[0]?.page_number || activeResult?.page_number || null;
  const activeAwaitingReview = Boolean(
    activeResult
    && activeResult.requires_verification
    && activeResult.result_id
    && !(activeResult.hr_reviews && activeResult.hr_reviews.length)
    && canVerifyCriteria
    && !shareContext,
  );

  reviewKeyHandler.current = (event: KeyboardEvent) => {
    // Hộp thoại đang mở thì phím thuộc về hộp thoại (nhập lý do, xác nhận hoàn tất).
    if (document.querySelector('[role="dialog"]')) return;
    // Đang lưu thì phím xác nhận không có nghĩa: tiêu chí chỉ hết "chờ HR" sau
    // khi backend trả lời, nên lần bấm thứ hai trong lúc chờ sẽ ghi thêm một
    // review CONFIRMED nữa cho đúng tiêu chí đó. Nút chuột đã bị disable vì
    // `reviewSaving`, đường bàn phím phải chặn cùng một điều kiện.
    const reviewInFlight = reviewSavingRef.current !== null;
    const shortcut = reviewShortcut(
      event,
      {
        canConfirm: activeAwaitingReview && !reviewInFlight,
        canReject: activeAwaitingReview,
        canOpenPage: Boolean(isPdf && activePage),
        hasNextApplication: Boolean(nextApplicantId),
        canFinish,
      },
      isTypingTarget(event.target),
    );
    if (!shortcut) return;
    event.preventDefault();
    switch (shortcut) {
      case 'next-criterion':
      case 'prev-criterion': {
        const nextIndex = moveCriterionIndex(activeCriterionIndex, criteriaResults.length, shortcut === 'next-criterion' ? 1 : -1);
        focusCriterion(criteriaResults[nextIndex]);
        return;
      }
      case 'confirm':
        if (activeResult?.result_id) void handleReview(activeResult.result_id, 'CONFIRMED');
        return;
      case 'reject':
        if (activeResult) setRejectRequest({ criterionId: activeResult.criterion_id, token: Date.now() });
        return;
      case 'open-page':
        if (activeResult && activePage) { setSelectedEvidenceId(activeResult.criterion_id); jumpToPage(activePage); }
        return;
      case 'next-application':
        if (nextApplicantId) router.push(keepContext(nextApplicantId));
        return;
      case 'finish':
        // Đi đúng đường của nút "Đã xử lý xong": hộp thoại hoàn tất hoặc đi thẳng
        // sang hồ sơ kế tuỳ `finishHasNothingToWrite`, không thêm đường tắt nào.
        startFinish();
        return;
      case 'show-shortcuts':
        setShortcutsOpen(true);
        return;
    }
  };

  // Hoàn tất hồ sơ = lặp lại đúng các API hiện có theo thứ tự nghiệp vụ:
  // review từng tiêu chí bị gắn cờ, rồi PATCH trạng thái theo APPLICATION_TRANSITIONS,
  // rồi điều hướng. Không có endpoint mới và không có bước nhảy trạng thái nào.
  // Chỉ tiêu chí người xem có quyền xác minh mới được đưa vào bước hoàn tất;
  // nếu không, hộp thoại sẽ gọi endpoint review và nhận 403.
  const pendingResults = canVerifyCriteria ? pendingCriteria.filter(result => Boolean(result.result_id)) : [];
  const canFinish = canWorkVerification && !shareContext;
  // Đề xuất trạng thái sau khi hoàn tất, chọn sẵn trong hộp thoại. Hộp thoại cũ
  // mở ở "Giữ nguyên trạng thái" nên HR phải tự suy ra bước tiếp theo, dù hồ sơ
  // đã có đủ dữ liệu để nói. Đây chỉ là giá trị chọn sẵn — đổi được, và vẫn phải
  // bấm nút hoàn tất.
  const mandatoryFailed = criteriaResults.some(result => result.category === 'MUST_HAVE' && result.outcome === 'NO_MATCH');
  const finishSuggestion = canUpdateStatus
    ? suggestFinishStatus({
      currentStatus,
      nextStatuses,
      mandatoryFailed,
      score: assessment?.matching_score ?? null,
    })
    : { status: '' as const, reason: 'NONE' as FinishSuggestionReason };
  const suggestionText: Record<FinishSuggestionReason, string> = {
    NONE: '',
    MANDATORY_FAILED: t('Có tiêu chí bắt buộc chưa đạt — đề xuất loại ở vòng sàng lọc; lý do vẫn cần bạn nhập.'),
    START_REVIEW: t('Hồ sơ còn ở trạng thái Mới — đề xuất chuyển sang Đang xem.'),
    READY_FOR_SHORTLIST: t('Điểm tổng hợp {0}% và không có tiêu chí bắt buộc nào chưa đạt — đề xuất Shortlist.', assessment?.matching_score ?? 0),
    ADVANCE_STAGE: t('Hồ sơ đã qua vòng sàng lọc — đề xuất chuyển sang Đang phỏng vấn.'),
  };
  const withCompletedFlag = (href: string) => {
    const [path, query = ''] = href.split('?');
    const search = new URLSearchParams(query);
    search.set('completed', '1');
    return `${path}?${search.toString()}`;
  };
  // Không còn tiêu chí chờ và không có bước trạng thái nào để ghi: hộp thoại chỉ
  // để bấm thêm hai lần cho một việc đã xong, nên nút chuyển thẳng sang hồ sơ kế.
  // Vẫn mở hộp thoại khi còn tiêu chí chờ, khi có đề xuất đổi trạng thái, hoặc
  // khi đây là hồ sơ cuối hàng đợi (HR cần thấy mình đang kết thúc ở đâu).
  const finishHasNothingToWrite = pendingResults.length === 0
    && (!canUpdateStatus || !finishSuggestion.status || finishSuggestion.status === currentStatus);
  const startFinish = () => {
    if (finishHasNothingToWrite && nextApplicantId) {
      recordUxEvent({ type: 'VERIFICATION_COMPLETED', at: Date.now(), application_id: applicantId });
      router.push(withCompletedFlag(keepContext(nextApplicantId)));
      return;
    }
    openFinish();
  };
  const openFinish = () => {
    setFinishStatus(finishSuggestion.status);
    setFinishReason('');
    setFinishNote('');
    setFinishAdvance(Boolean(nextApplicantId));
    setFinishError(null);
    setFinishOpen(true);
  };
  // Còn lại đúng một điều kiện chặn: loại hồ sơ mà không nêu lý do. Cam kết đã
  // đối chiếu nằm ngay trên nút, nên bấm nút là chính lời cam kết — không còn
  // một ô đánh dấu riêng để bấm thêm một lần nữa.
  const finishBlocked = finishStatus.startsWith('REJECTED') && !finishReason.trim();
  const handleFinish = async () => {
    if (finishing || finishBlocked) return;
    setFinishing(true);
    setFinishError(null);
    try {
      for (const result of pendingResults) {
        await assessmentsApi.reviewCriterionResult(result.result_id as string, 'CONFIRMED');
      }
      if (canUpdateStatus && finishStatus && finishStatus !== application.application_status) {
        await applicationsApi.updateStatus(applicantId, finishStatus, finishReason.trim() || undefined, finishNote.trim() || undefined);
        if (finishReason.trim()) setRecentReasons(rememberReason(positionId, finishReason));
      }
      setFinishOpen(false);
      recordUxEvent({ type: 'VERIFICATION_COMPLETED', at: Date.now(), application_id: applicantId });
      const target = finishAdvance && nextApplicantId ? keepContext(nextApplicantId) : backHref;
      router.push(withCompletedFlag(target));
    } catch (err: any) {
      // Do not claim completion: some steps may already be stored (they are
      // append-only / transition-checked), so say that and stay on the profile.
      setFinishError(err.response?.data?.detail
        || t('Không thể hoàn tất hồ sơ. Một số bước có thể đã được lưu nhưng hồ sơ chưa được chuyển; kiểm tra lại.'));
    } finally {
      setFinishing(false);
    }
  };

  return (
    <Box>
      {nextApplicantId && <PrefetchProfile applicantId={nextApplicantId} href={keepContext(nextApplicantId)} />}
      {/* Back button */}
      <Button
        component={Link}
        href={backHref}
        startIcon={<ArrowBackIcon />}
        sx={{ color: '#0A2B57', mb: 2 }}
      >
        {canBrowseProfiles && !shareContext ? t("Quay lại danh sách xếp hạng") : t("Quay lại shortlist")}
      </Button>

      {/* Thanh dính gọn lại ở màn hẹp: hai hàng ở 390px — hàng đầu giữ ngữ cảnh,
          bộ đếm tiêu chí, "Hoàn tất" và hai nút điều hướng dạng icon; hàng sau giữ
          tiêu chí đang chọn cùng hai quyết định với nhãn đầy đủ. Từ 600px trở
          lên vẫn là một hàng như cũ. Việc chính vẫn nằm ngay trên thanh: còn bao
          nhiêu tiêu chí chờ, và hai quyết định của tiêu chí đang chọn — trước đây
          phải cuộn xuống đúng thẻ bằng chứng, mà trên điện thoại thẻ đang xem
          thường đã trôi khỏi màn hình sau khi đọc CV. */}
      <StickyActionBar>
        <Box
          sx={{
            display: 'flex',
            flexDirection: 'row',
            alignItems: 'center',
            columnGap: { sm: 1.5, md: 2 },
            rowGap: 1,
            flexWrap: 'wrap',
            // Hai nhóm đầu/cuối phải nằm chung hàng ở màn hẹp, nên ở đó các Box
            // nhóm chuyển sang `display: contents` và con của chúng được xếp bằng
            // `order` (0 ngữ cảnh → 1 bộ đếm → 2 hoàn tất → 3,4 điều hướng →
            // 5 tiêu chí → 6,7 hai quyết định). Từ 600px trở lên trả lại ba nhóm
            // như cũ, nên thứ tự và khoảng cách không đổi.
          }}
        >
          <Box sx={{ display: { xs: 'contents', sm: 'flex' }, alignItems: 'center', gap: 1, minWidth: 0, flex: { sm: 1 } }}>
            <Box sx={{ minWidth: 0, flex: { xs: '1 1 60px', sm: 1 }, order: { xs: 0 } }}>
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ display: 'block', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
              >
                {navigationIndex >= 0
                  ? t("Hồ sơ {0}/{1} trong hàng đợi đang xem", navigationIndex + 1, browseTotal)
                  : t("Đang xem chi tiết hồ sơ")}
                {assessment?.matching_status === 'NEEDS_HR_VERIFICATION' ? ` · ${t("Cần HR xác minh")}` : ''}
              </Typography>
              {/* Ở 390px dòng này chỉ còn phần "Hồ sơ 3/6": chỗ đã nhường cho bộ
                  đếm, Hoàn tất và hai nút điều hướng trên cùng một hàng. */}
            </Box>
            {canVerifyCriteria && !shareContext && flaggedCriteria.length > 0 && (
              <Chip
                size="small"
                data-testid="sticky-pending"
                // Màn hẹp chỉ đủ chỗ cho "2/2"; nhãn đầy đủ giữ từ 600px trở lên và
                // vẫn là tên đọc được của chip cho trình đọc màn hình.
                aria-label={pendingCriteria.length > 0
                  ? t('Còn {0}/{1} tiêu chí chờ', pendingCriteria.length, flaggedCriteria.length)
                  : t('Đủ {0}/{0} tiêu chí', flaggedCriteria.length)}
                label={(
                  <>
                    <Box component="span" sx={{ display: { xs: 'none', sm: 'inline' } }}>
                      {pendingCriteria.length > 0
                        ? t('Còn {0}/{1} tiêu chí chờ', pendingCriteria.length, flaggedCriteria.length)
                        : t('Đủ {0}/{0} tiêu chí', flaggedCriteria.length)}
                    </Box>
                    <Box component="span" sx={{ display: { xs: 'inline', sm: 'none' } }}>
                      {`${pendingCriteria.length}/${flaggedCriteria.length}`}
                    </Box>
                  </>
                )}
                sx={{
                  order: { xs: 1 },
                  flexShrink: 0,
                  backgroundColor: pendingCriteria.length === 0 ? '#ECFDF3' : '#FFFAEB',
                  color: pendingCriteria.length === 0 ? '#067647' : '#B54708',
                  fontWeight: 700,
                }}
              />
            )}
          </Box>
          {canVerifyCriteria && !shareContext && flaggedCriteria.length > 0 && (
            <Box sx={{ display: { xs: 'contents', sm: 'flex' }, alignItems: 'center', gap: 1, minWidth: 0, flex: { sm: '0 1 auto' } }}>
              {/* Tên tiêu chí phải đọc được ngay trên thanh, không chỉ trong tooltip:
                  trên điện thoại không có hover, nên HR chỉ thấy hai nút mà không biết
                  đang quyết định cho tiêu chí nào. Cắt bằng ellipsis để vẫn gọn ở 390px. */}
              {activeResult && (
                <Chip
                  size="small"
                  variant="outlined"
                  data-testid="sticky-criterion"
                  label={t('Đang chọn: {0}', activeResult.criterion_name)}
                  sx={{
                    order: { xs: 5 },
                    // Ở màn hẹp phải nhường chỗ cho hai nút quyết định: `1 1 auto`
                    // làm chip chiếm trọn hàng và đẩy hai nút xuống hàng thứ ba.
                    flex: { xs: '1 1 0px', sm: '1 1 auto' },
                    minWidth: 0,
                    maxWidth: { xs: 'none', sm: 360 },
                    borderColor: '#D0D5DD',
                    backgroundColor: '#F9FAFB',
                    '& .MuiChip-label': {
                      display: 'block',
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    },
                  }}
                />
              )}
              <Tooltip title={activeResult ? t('Đang chọn: {0}', activeResult.criterion_name) : ''}>
                <Box component="span" sx={{ display: 'inline-flex', flexShrink: 0, order: { xs: 6 } }}>
                  <Button
                    size="small"
                    variant="contained"
                    color="secondary"
                    data-testid="sticky-confirm"
                    disabled={!activeAwaitingReview || reviewSaving !== null}
                    sx={{ whiteSpace: 'nowrap' }}
                    onClick={() => { if (activeResult?.result_id) void handleReview(activeResult.result_id, 'CONFIRMED'); }}
                  >
                    {/* Một bộ từ cho cả hai khổ: `Đúng`/`Sai` ở màn hẹp đọc như
                        kết luận về tiêu chí, trong khi nút này nói về trích dẫn —
                        và từ 600px lại đổi thành `Xác nhận`/`Đánh dấu sai` cùng
                        một hành động. Hai nhãn đầy đủ vẫn vừa một hàng ở 390px,
                        nên không cần bản rút gọn. */}
                    {t('Xác nhận')}
                  </Button>
                </Box>
              </Tooltip>
              <Button
                size="small"
                variant="outlined"
                color="error"
                data-testid="sticky-reject"
                disabled={!activeAwaitingReview}
                sx={{ order: { xs: 7 }, flexShrink: 0, whiteSpace: 'nowrap' }}
                onClick={() => { if (activeResult) setRejectRequest({ criterionId: activeResult.criterion_id, token: Date.now() }); }}
              >
                {t('Đánh dấu sai')}
              </Button>
            </Box>
          )}
          {/* Hoàn tất và điều hướng hồ sơ: ở 390px nằm chung hàng với ngữ cảnh và
              bộ đếm (order 2–4). Điều hướng chỉ còn icon ở màn hẹp — hai nút quyết
              định vẫn giữ nhãn đầy đủ ở hàng dưới. */}
          <Box sx={{ display: { xs: 'contents', sm: 'flex' }, alignItems: 'center', gap: 1, flexWrap: 'wrap', minWidth: 0 }}>
            {canFinish && (
              <Button
                variant="contained"
                color="secondary"
                size="small"
                startIcon={<CheckCircleOutlineIcon />}
                onClick={startFinish}
                data-testid="finish-application"
                sx={{ order: { xs: 2 }, whiteSpace: 'nowrap', '& .MuiButton-startIcon': { display: { xs: 'none', sm: 'inline-flex' } } }}
              >
                <CompactLabel compact={t('Hoàn tất')} full={t('Đã xử lý xong hồ sơ này')} />
              </Button>
            )}
            {previousApplicantId ? (
              <Button component={Link} href={keepContext(previousApplicantId)} aria-label={t("Hồ sơ trước")} variant="outlined" size="small" startIcon={<NavigateBeforeIcon />} sx={{ order: { xs: 3 }, minWidth: { xs: 40 }, px: { xs: 1, sm: 2 }, whiteSpace: 'nowrap', '& .MuiButton-startIcon': { m: { xs: 0, sm: '0 8px 0 -4px' } } }}><Box component="span" sx={{ display: { xs: 'none', sm: 'inline' } }}>{t("Hồ sơ trước")}</Box></Button>
            ) : (
              <Button aria-label={t("Hồ sơ trước")} variant="outlined" size="small" startIcon={<NavigateBeforeIcon />} disabled sx={{ order: { xs: 3 }, minWidth: { xs: 40 }, px: { xs: 1, sm: 2 }, whiteSpace: 'nowrap', '& .MuiButton-startIcon': { m: { xs: 0, sm: '0 8px 0 -4px' } } }}><Box component="span" sx={{ display: { xs: 'none', sm: 'inline' } }}>{t("Hồ sơ trước")}</Box></Button>
            )}
            {nextApplicantId ? (
              <Button component={Link} href={keepContext(nextApplicantId)} aria-label={t("Hồ sơ tiếp theo")} variant="contained" color="secondary" size="small" endIcon={<NavigateNextIcon />} sx={{ order: { xs: 4 }, minWidth: { xs: 40 }, px: { xs: 1, sm: 2 }, whiteSpace: 'nowrap', '& .MuiButton-endIcon': { m: { xs: 0, sm: '0 -4px 0 8px' } } }}><Box component="span" sx={{ display: { xs: 'none', sm: 'inline' } }}>{t("Hồ sơ tiếp theo")}</Box></Button>
            ) : (
              <Button aria-label={t("Hồ sơ tiếp theo")} variant="outlined" size="small" endIcon={<NavigateNextIcon />} disabled sx={{ order: { xs: 4 }, minWidth: { xs: 40 }, px: { xs: 1, sm: 2 }, whiteSpace: 'nowrap', '& .MuiButton-endIcon': { m: { xs: 0, sm: '0 -4px 0 8px' } } }}><Box component="span" sx={{ display: { xs: 'none', sm: 'inline' } }}>{t("Hồ sơ tiếp theo")}</Box></Button>
            )}
          </Box>
        </Box>
      </StickyActionBar>

      {/* Một dòng nói phím tắt, chỉ cho người thực sự xác minh được hồ sơ. Không
          có nó thì phím tắt là tính năng ẩn: HR không đoán ra j/k/1/2/n. */}
      {canWorkVerification && !shareContext && (
        <Typography variant="caption" color="text.secondary" data-testid="review-shortcuts" sx={{ display: 'block', mb: 1.5 }}>
          {t('Phím tắt: j/k chọn tiêu chí · 1 xác nhận (tự sang tiêu chí kế tiếp) · 2 đánh dấu sai · Enter mở trang CV · n hồ sơ tiếp theo · f hoàn tất hồ sơ · ? xem bảng phím tắt')}
        </Typography>
      )}

      {/* Warnings */}
      {(application.file_processing_status === 'NEEDS_HR_REVIEW' || application.has_duplicate_warning) && (
        <Alert
          severity="warning"
          sx={{ mb: 2, border: '1px solid #FEDF89' }}
        >
          {application.file_processing_status === 'NEEDS_HR_REVIEW' && (
            <>
              <Typography variant="body2">
                <strong>{t("CV cần được HR xem lại:")}</strong> {application.file_error ? localizeServerMessage(application.file_error, locale) : t("File CV có vấn đề (lỗi xử lý, định dạng quét/OCR cần thiết, hoặc bị mã hóa).")}
              </Typography>
                                {caps.reprocessCv && (
                <Box sx={{ mt: 1, display: 'flex', gap: 1, alignItems: 'center', flexWrap: 'wrap' }}>
                  <Button size="small" variant="contained" color="warning" startIcon={<ReplayIcon />} disabled={reprocessing} onClick={handleReprocess}>
                    {reprocessing ? t("Đang xử lý lại…") : t("Xử lý lại CV")}
                  </Button>
                  {reprocessError && <Typography variant="body2" color="error">{reprocessError}</Typography>}
                </Box>
              )}
            </>
          )}
          {application.has_duplicate_warning && (
            <Typography variant="body2" sx={{ mt: application.file_processing_status === 'NEEDS_HR_REVIEW' ? 0.5 : 0 }}>
              <strong>{t("Cảnh báo trùng lặp:")}</strong> {t("Phát hiện hồ sơ có thể đã tồn tại trong hệ thống. Vui lòng kiểm tra lại trước khi đưa ra quyết định.")}</Typography>
          )}
        </Alert>
      )}

      {/* Applicant Header. The name is the h1 here and is deliberately NOT
          repeated in the sticky bar above, so the first screen spends its space
          on the verdict and the criteria instead of on the same name twice. */}
      <Box sx={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 2, flexWrap: 'wrap', mb: 2 }}>
        <Box>
          <Typography variant="h1" sx={{ fontSize: 24, color: '#0A2B57', mb: 0.5 }}>
            {application.identity?.display_name || t("Hồ sơ ứng viên")}
          </Typography>
          <Box sx={{ display: 'flex', gap: 2, alignItems: 'center', mt: 1, flexWrap: 'wrap' }}>
            <Typography variant="body2" color="text.secondary" fontFamily="monospace">
              ID: {application.application_id.slice(0, 8)}...
            </Typography>
            {/* Tên tệp gốc là tham chiếu: tên ứng viên nay đọc từ nội dung CV,
                nhưng HR vẫn cần biết hồ sơ này đến từ tệp nào. */}
            {application.documents?.[0]?.original_filename && (
              <Typography variant="caption" color="text.secondary" fontFamily="monospace">
                {t("Tệp gốc:")} {application.documents[0].original_filename}
              </Typography>
            )}
            {application.file_processing_status === 'PROCESSING' && (
              <Chip label={t("Đang xử lý CV")} size="small" />
            )}
            {/* Tệp vào hệ thống trong lúc máy quét virus không chạy (chỉ có thể
                xảy ra khi bật cờ thử nghiệm). Nói thẳng ra thay vì để HR tưởng
                mọi tệp đều đã được quét. */}
            {application.documents?.[0]?.scan_state === 'UNSCANNED' && (
              <Chip label={t("Tệp chưa quét virus")} size="small" sx={{ backgroundColor: '#FEF0C7', color: '#B54708' }}
                title={t('Tệp được nhận trong lúc máy quét virus không hoạt động. Hãy cân nhắc trước khi mở tệp.')} />
            )}
            {application.has_duplicate_warning && (
              <Chip label={t("Hồ sơ trùng lặp")} size="small" sx={{ backgroundColor: '#FEF0C7', color: '#B54708' }} />
            )}
            {assessment && (
              <>
                {assessment.matching_status === 'MEETS_MANDATORY' && (
                  <StatusBadge type="match-meets" label={t("Đáp ứng bắt buộc")} />
                )}
                {assessment.matching_status === 'NEEDS_HR_VERIFICATION' && (
                  <StatusBadge type="match-verify" label={t("Cần HR xác minh")} />
                )}
                {assessment.matching_status === 'POSSIBLE_MISMATCH' && (
                  <StatusBadge type="match-mismatch" label={t("Có dấu hiệu miss-match")} />
                )}
                {/* Trace là công cụ chẩn đoán, không phải kết luận: mở tab mới để
                    HR không mất màn hình đang chấm. Chỉ hiện khi backend trả
                    liên kết — thiếu host/project id thì không có nút. */}
                {assessment.langfuse_trace_url && (
                  <Button
                    size="small"
                    variant="text"
                    component="a"
                    href={assessment.langfuse_trace_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    sx={{ textTransform: 'none' }}
                  >
                    {t("Mở trace trong Langfuse")}
                  </Button>
                )}
                {/* Nhãn môi trường đọc từ chính lần chấm đó. Đổi cấu hình sau này
                    không làm nhãn cũ đổi theo — nhãn phải nói về trace đang mở,
                    không phải về cấu hình hiện tại. */}
                {assessment.langfuse_trace_url && assessment.langfuse_environment && (
                  <Typography variant="caption" sx={{ color: '#667085', alignSelf: 'center' }}>
                    {t("môi trường: {0}", assessment.langfuse_environment)}
                  </Typography>
                )}
              </>
            )}
            {statusLabel && <StatusBadge type={statusLabel.badge} label={t(statusLabel.label)} />}
            {/* Lịch phỏng vấn đặt ngay trong hồ sơ: HR đang đứng ở đây khi quyết
                định mời phỏng vấn, bắt họ sang màn khác rồi tìm lại đúng ứng
                viên là thêm hai bước cho một quyết định đã có trong đầu. */}
            {caps.updateStatus && (
              <Box sx={{ width: '100%', mt: 1 }}>
                <InterviewPanel applicationId={application.application_id} />
              </Box>
            )}
            {/* Ai đang giữ hồ sơ: không có dòng này thì hai HR cùng vị trí không
                biết mình có đang làm trùng việc của nhau hay không. */}
            <Chip
              size="small"
              data-testid="application-owner"
              variant={application.assigned_to ? 'filled' : 'outlined'}
              sx={application.assigned_to ? { backgroundColor: '#E8F1FC', color: '#0A2B57', fontWeight: 600 } : undefined}
              label={application.assigned_to
                ? t('Phụ trách: {0}', application.assigned_to === currentUserId ? t('Bạn') : (application.assigned_to_name || t('HR khác')))
                : t('Chưa ai nhận')}
            />
            {notes.length > 0 && (
              <Chip
                size="small"
                data-testid="hr-note-count"
                label={t('{0} ghi chú riêng tư', notes.length)}
                onClick={() => document.getElementById('hr-notes')?.scrollIntoView({ behavior: 'smooth', block: 'center' })}
                sx={{ backgroundColor: '#FFFAEB', color: '#B54708', fontWeight: 600 }}
              />
            )}
          </Box>
        </Box>

        <Box sx={{ display: 'flex', gap: 1, flexWrap: 'wrap' }}>
          <Button
            variant="outlined"
            startIcon={<GetAppIcon />}
            onClick={handleDownloadCv}
            disabled={cvDownloading || !caps.viewCv}
            sx={{ borderColor: '#0A2B57', color: '#0A2B57' }}
          >{t("Tải CV gốc")}</Button>
          {caps.updateStatus && currentUserId && (
            <Button
              size="small"
              variant="outlined"
              data-testid="claim-application"
              disabled={claiming}
              onClick={handleAssignment}
              sx={{ borderColor: '#0A2B57', color: '#0A2B57' }}
            >{claiming
              ? t('Đang lưu…')
              : application.assigned_to === currentUserId ? t('Bỏ nhận hồ sơ') : t('Nhận hồ sơ')}
            </Button>
          )}
          {canUpdateStatus && nextStatuses.length > 0 && (
            <FormControl size="small" sx={{ minWidth: 220 }}>
              <InputLabel id="application-status-label">{t("Cập nhật trạng thái")}</InputLabel>
              <Select
                labelId="application-status-label"
                value=""
                label={t("Cập nhật trạng thái")}
                onChange={(e) => {
                  if (e.target.value) {
                    setNewStatus(e.target.value);
                    setStatusReason(''); setStatusNote(''); setStatusError(null);
                    setStatusDialogOpen(true);
                  }
                }}
              >
                {nextStatuses.map(code => (
                  <MenuItem key={code} value={code}>{t(APPLICATION_STATUSES[code].label)}</MenuItem>
                ))}
              </Select>
            </FormControl>
          )}
          {canUpdateStatus && currentStatus && nextStatuses.length === 0 && (
            <Chip label={t("Hồ sơ đã kết thúc")} size="small" color="default" />
          )}
        </Box>
      </Box>

      {cvError && <Alert severity="error" sx={{ mb: 2 }}>{t(cvError)}</Alert>}

      {/* Option (c) of the review decision: an application leaves the "needs
          verification" queue only when every flagged criterion has been checked,
          and until then the remaining work is stated in numbers. One review is
          not "done", and treating it as done would hide the rest. */}
      {canViewEvidence && flaggedCriteria.length > 0 && (
        <Box
          data-testid="verification-progress"
          sx={{ display: 'flex', alignItems: 'center', gap: 1, mb: 2, flexWrap: 'wrap' }}
        >
          <Chip
            size="small"
            sx={{ backgroundColor: pendingCriteria.length === 0 ? '#ECFDF3' : '#FFFAEB', color: pendingCriteria.length === 0 ? '#067647' : '#B54708', fontWeight: 700 }}
            label={
              pendingCriteria.length === 0
                ? t('Đã xác minh đủ {0}/{0} tiêu chí cần kiểm', flaggedCriteria.length)
                : t('Đã xác minh {0}/{1} tiêu chí cần kiểm', flaggedCriteria.length - pendingCriteria.length, flaggedCriteria.length)
            }
          />
          <Typography variant="caption" color="text.secondary">
            {pendingCriteria.length === 0
              ? t('Hồ sơ sẽ rời hàng đợi "Cần xác minh". Trạng thái hồ sơ không thay đổi.')
              : t('Xác minh nốt {0} tiêu chí còn lại để hồ sơ rời hàng đợi "Cần xác minh".', pendingCriteria.length)}
          </Typography>
        </Box>
      )}

      {/* Verdict strip. Three numbers on one row: the reviewer decides "do I
          trust this score?" before scrolling, which is exactly what the old
          three-card block pushed below the fold. The "not enough data" warning
          lives here now instead of in its own banner. */}
      {assessment && (
        <Card sx={{ mb: 3 }}>
          <CardContent sx={{ display: 'grid', gridTemplateColumns: { xs: '1fr', sm: 'repeat(3, 1fr)' }, gap: 2, py: 1.75, '&:last-child': { pb: 1.75 } }}>
            <Box>
              {/* The old label ("Điểm trên tiêu chí đã có bằng chứng") read as
                  "the score counts only criteria that have evidence", which is the
                  opposite of what the number is. It is a weighted total over the
                  whole rubric; how much of it rests on verified quotes is the
                  coverage figure next to it. */}
              <Typography variant="caption" color="text.secondary">{t("Điểm tổng hợp")}</Typography>
              <Typography
                variant="h3"
                sx={{
                  fontSize: 28,
                  fontWeight: 'bold',
                  lineHeight: 1.2,
                  color: isLowCoverage(assessment.evidence_coverage, assessment.coverage_threshold) ? '#B54708' :
                          assessment.matching_score != null && assessment.matching_score >= 80 ? '#067647' :
                          assessment.matching_score != null && assessment.matching_score >= 60 ? '#0A2B57' : '#B54708',
                }}
              >
                {assessment.matching_score !== null ? `${assessment.matching_score}%` : t("Chưa chấm")}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }} data-testid="score-explanation">
                {t("Trên {0} tiêu chí; {1} tiêu chí có trích dẫn đã xác minh", criteriaResults.length, verifiedCriteriaCount)}
              </Typography>
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">{t("Độ phủ bằng chứng")}</Typography>
              <Typography
                variant="h3"
                sx={{
                  fontSize: 28,
                  fontWeight: 'bold',
                  lineHeight: 1.2,
                  color: assessment.coverage_threshold != null && (assessment.evidence_coverage || 0) >= assessment.coverage_threshold ? '#067647' : '#B54708',
                }}
              >
                {assessment.evidence_coverage !== null ? `${Math.round(assessment.evidence_coverage * 100)}%` : '-'}
              </Typography>
              {isLowCoverage(assessment.evidence_coverage, assessment.coverage_threshold) && (
                <Typography variant="caption" color="#B54708" sx={{ display: 'block' }}>{t("Chưa đủ dữ liệu để xếp hạng ổn định. Điểm chỉ mang tính tham khảo; HR cần kiểm tra bằng chứng trước khi quyết định.")}</Typography>
              )}
            </Box>
            <Box>
              <Typography variant="caption" color="text.secondary">{t("Số tiêu chí đánh giá")}</Typography>
              <Typography variant="h3" sx={{ fontSize: 28, fontWeight: 'bold', lineHeight: 1.2, color: '#0A2B57' }}>
                {canViewEvidence ? criteriaResults.length : '—'}
              </Typography>
              <Typography variant="caption" color="text.secondary" sx={{ display: 'block' }}>
                {canViewEvidence ? t("{0} đáp ứng, {1} chưa rõ", criteriaResults.filter(r => r.outcome === 'MATCH' || r.outcome === 'STRONG_MATCH').length, criteriaResults.filter(r => r.outcome === 'UNCLEAR').length) : t("Chỉ được phép xem tóm tắt")}
              </Typography>
            </Box>
          </CardContent>
        </Card>
      )}

      {/* Đặt NGOÀI khối card điểm và đứng TRƯỚC cảnh báo độ phủ thấp: khi model
          chính hết quota và hệ thống lặng lẽ chuyển sang model dự phòng, độ phủ
          tụt chính là hậu quả — nói "độ phủ thấp" mà không nói vì sao thì người
          đọc sẽ quy cho ứng viên. */}
      {/* Hồ sơ đang chờ quota: nói rõ hệ thống đang làm gì, để HR không đi chấm
          tay một việc đã hẹn giờ — chấm tay bằng model khác chính là vấn đề mà
          việc hoãn này sinh ra để tránh. */}
      {application.assessment_deferred && !assessment && (
        <Alert severity="info" sx={{ mb: 2 }} data-testid="assessment-deferred-alert">
          {t("Nhà cung cấp AI đang hết quota nên hồ sơ này chưa được chấm. Hệ thống sẽ tự chấm lại khi quota trở lại. Không cần làm gì — và đừng chấm tay bằng một model khác, vì kết quả đó sẽ không so sánh được với phần còn lại của bảng xếp hạng.")}
        </Alert>
      )}

      {assessment?.fallback_used && (
        <Alert severity="warning" sx={{ mb: 2 }} data-testid="fallback-scoring-alert">
          {t("Hồ sơ này được chấm bằng model dự phòng vì model chính lỗi hoặc hết quota. Kết quả không so sánh được với hồ sơ chấm bằng model chính — độ phủ và điểm thường thấp hơn, có khi chỉ vì model dự phòng thận trọng hơn chứ không phải ứng viên yếu hơn. Hãy chấm lại khi model chính hoạt động trở lại trước khi dùng kết quả này để loại ứng viên.")}
        </Alert>
      )}

      {error && (
        <Alert severity="error" sx={{ mb: 3 }} onClose={() => setError(null)}>
          {t(error)}
        </Alert>
      )}

      {/* Side-by-side layout: Evidence on left, CV on right */}
      <Grid container spacing={3} alignItems="flex-start">
        {/* Left Column: Criteria Assessment & Evidence */}
        <Grid item xs={12} md={6}>
          <Typography variant="h4" sx={{ fontSize: 16, fontWeight: 600, color: '#0A2B57', mb: 2 }}>{t("Kết quả đánh giá theo tiêu chí")}</Typography>

          {criteriaResults.length === 0 ? (
            <Card>
              <CardContent sx={{ textAlign: 'center', py: 6, color: 'text.secondary' }}>{assessment && !canViewEvidence ? t("Bản đánh giá này chỉ được chia sẻ ở chế độ tóm tắt.") : t("Chưa có kết quả đánh giá cho hồ sơ này")}</CardContent>
            </Card>
          ) : (
            <Box sx={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              {criteriaResults.map((result) => (
                <EvidenceCard
                  key={result.criterion_id}
                  result={result}
                  criterion={criteriaById[result.criterion_id]}
                  isPdf={isPdf}
                  hasCv={Boolean(cvUrl)}
                  selected={selectedEvidenceId === result.criterion_id}
                  active={activeResult?.criterion_id === result.criterion_id}
                  rejectRequest={rejectRequest && rejectRequest.criterionId === result.criterion_id ? rejectRequest : null}
                  canReview={canVerifyCriteria && !shareContext && reviewSaving === null}
                  onReview={handleReview}
                  onVerdict={canVerifyCriteria && !shareContext ? handleVerdict : undefined}
                  onJumpToPage={(page, criterionId) => { setSelectedEvidenceId(criterionId); jumpToPage(page); }}
                  notes={notesForCriterion(notes, result.criterion_id)}
                  onAddNote={caps.manageHrNotes ? (content => addNote(content, result.criterion_id)) : undefined}
                />
              ))}
            </Box>
          )}
        </Grid>

        {/* Right Column: CV Viewer.
            Sticky, because the work is comparing a quote in criterion 3 with page 4
            of the CV: once the viewer scrolls away the reviewer has to scroll back
            up for every single criterion. Measured before this change: at the last
            criterion the viewer sat 637px above the fold while 900px of the right
            column was empty. Sticky turns the empty column into the CV.
            Only from md up — on a phone the columns stack and sticky would pin the
            CV over the evidence it is supposed to be compared with. */}
        {/* alignSelf stays flex-start: a sticky element can only travel through the
            gap between its own height and its parent's. Stretching the item to the
            container's full height leaves zero gap, and sticky then silently behaves
            like a normal block — which is exactly what the first attempt measured. */}
        {/* top must clear BOTH the fixed 64px header and the sticky queue bar
            (76px + 67px ≈ 143px). At top:88 the bar covered the "CV gốc" heading
            entirely — the viewer was on screen but its own title was not. */}
        {/* A sticky element stops at its container's bottom edge: it can only travel
            through the gap between its own height and the container's, so at the
            last criterion its position is `container bottom - item height`, not
            `top: 152`. Đo trên 1440×900: container kết thúc ở 695px, item cao 606px
            → item dừng ở 89px và tiêu đề "CV gốc" thành 118px, tức vẫn nằm dưới
            thanh hàng đợi (hết ở 143px). Trong 606px đó có 32px padding-bottom nằm
            **bên trong** item dính — khoảng trống chết, chỉ làm item cao thêm và
            đi được ít hơn. Bỏ nó (cùng việc hạ chiều cao thẻ trong CVDocumentViewer)
            là hai nguồn duy nhất của phép tính này. Thêm padding vào đây sẽ làm
            tiêu đề tụt lên, đúng như lần đo trước (−89px), nên đừng thêm lại. */}
        <Grid item xs={12} md={6} sx={{ position: { md: 'sticky' }, top: { md: 152 }, alignSelf: { md: 'flex-start' } }}>
          <CVDocumentViewer
            cvUrl={cvUrl}
            cvError={cvError}
            isPdf={isPdf}
            canViewCv={caps.viewCv}
            selectedPage={selectedPage}
            onPageChange={jumpToPage}
            requested={cvRequested}
            loading={cvLoading}
            onRequest={loadCv}
            docxBlocks={cvDocx}
            docxError={cvDocxError}
          />
        </Grid>
      </Grid>

      {/* Hai panel anh em phải có key khác nhau: trước đây cả hai cùng key
          {applicantId}, và React gặp hai children trùng key đã mount thêm một bản
          "Profile ứng viên" sau mỗi lần trang render — bản cũ không được gỡ, mỗi
          bản lại tự tải /profile của hồ sơ. Một hồ sơ 6 tiêu chí vì thế gọi
          /profile 16 lần. Key theo loại panel để mỗi panel vẫn được dựng lại khi
          đổi hồ sơ (dữ liệu cũ không dính sang hồ sơ mới) mà không đụng nhau. */}
      {caps.viewCv && <CandidateProfilePanel key={`profile-${applicantId}`} applicationId={applicantId} canEdit={caps.editProfile} onSaved={() => { loadData(); }} />}
      {caps.manageHrNotes && (
        <HRNotesPanel
          key={`notes-${applicantId}`}
          notes={generalNotes(notes)}
          loading={notesLoading}
          error={notesError}
          onAdd={content => addNote(content)}
          onOpen={() => setNotesRequested(true)}
          criterionNoteCount={summarizeCriterionNotes(notes).criteriaWithNotes}
        />
      )}

      {caps.viewStatusHistory && (
        <Accordion
          disableGutters
          elevation={0}
          onChange={(_event, expanded) => { if (expanded) void loadStatusHistory(); }}
          sx={{ mb: 3, border: '1px solid #E4E7EC', borderRadius: '8px !important', '&:before': { display: 'none' } }}
        >
          <AccordionSummary expandIcon={<ExpandMoreIcon />} aria-controls="status-history-content" id="status-history-header">
            <Typography fontWeight={600}>{t("Lịch sử trạng thái ")}{history.length > 0 && `(${history.length})`}</Typography>
          </AccordionSummary>
          <AccordionDetails id="status-history-content">
            {historyLoading && history.length === 0 ? <CircularProgress size={20} /> : historyError ? <Alert severity="error">{t(historyError)}</Alert> : history.length === 0 ? (
              <Typography variant="body2" color="text.secondary">{t("Chưa có thay đổi trạng thái.")}</Typography>
            ) : history.map(event => (
              <Box key={event.event_id} sx={{ py: 1.5, borderTop: '1px solid #EDF1F5' }}>
                <Typography variant="body2" fontWeight={600}>
                  {event.previous_status && isApplicationStatus(event.previous_status) ? t(APPLICATION_STATUSES[event.previous_status].label) : event.previous_status || '—'} →{' '}
                  {isApplicationStatus(event.new_status) ? t(APPLICATION_STATUSES[event.new_status].label) : event.new_status}
                </Typography>
                <Typography variant="caption" color="text.secondary">{event.changed_by_name || 'HR'} · {new Date(event.changed_at).toLocaleString(dateLocale)}</Typography>
                {event.reason && <Typography variant="body2" sx={{ mt: 0.5, whiteSpace: 'pre-wrap' }}>{t("Lý do: ")}{event.reason}</Typography>}
                {event.note && <Typography variant="body2" color="text.secondary" sx={{ whiteSpace: 'pre-wrap' }}>{t("Ghi chú: ")}{event.note}</Typography>}
              </Box>
            ))}
          </AccordionDetails>
        </Accordion>
      )}

      {/* Bảng phím tắt: mọi phím đang có hiệu lực, ở một chỗ. Trước đây chỉ có
          một dòng chữ dài ở đầu trang nên HR phải nhớ hoặc cuộn lại. */}
      <Dialog open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} maxWidth="xs" fullWidth data-testid="shortcuts-dialog">
        <DialogTitle>{t('Phím tắt khi duyệt hồ sơ')}</DialogTitle>
        <DialogContent dividers>
          <Typography variant="body2" sx={{ py: 0.5 }}>{t('j / k — chọn tiêu chí kế tiếp hoặc trước đó')}</Typography>
          <Typography variant="body2" sx={{ py: 0.5 }}>{t('1 — xác nhận trích dẫn, tự sang tiêu chí kế tiếp')}</Typography>
          <Typography variant="body2" sx={{ py: 0.5 }}>{t('2 — đánh dấu sai và mở hộp thoại nhập lý do')}</Typography>
          <Typography variant="body2" sx={{ py: 0.5 }}>{t('Enter — mở trang CV của tiêu chí đang chọn')}</Typography>
          <Typography variant="body2" sx={{ py: 0.5 }}>{t('n — sang hồ sơ tiếp theo')}</Typography>
          <Typography variant="body2" sx={{ py: 0.5 }} data-testid="shortcut-finish">{t('f — đã xử lý xong hồ sơ này')}</Typography>
          <Typography variant="body2" sx={{ py: 0.5 }}>{t('? — mở bảng phím tắt này')}</Typography>
          <Typography variant="body2" sx={{ py: 0.5 }}>{t('Esc — đóng bảng hoặc hộp thoại')}</Typography>
        </DialogContent>
        <DialogActions sx={{ p: 2 }}>
          <Button onClick={() => setShortcutsOpen(false)}>{t('Đóng')}</Button>
        </DialogActions>
      </Dialog>

      {/* Status changes follow the server transition matrix. */}
      <Dialog open={statusDialogOpen} onClose={() => !statusSubmitting && setStatusDialogOpen(false)} maxWidth="sm" fullWidth>
        <DialogTitle>{t("Xác nhận chuyển sang: ")}{selectedLabel}</DialogTitle>
        <DialogContent dividers>
          <Typography variant="body2" sx={{ mb: 2 }}>{t("            Trạng thái hiện tại:")} <strong>{statusLabel ? t(statusLabel.label) : ""}</strong>{t(". Quyết định và lý do sẽ được lưu vào lịch sử hồ sơ.")}</Typography>
          {statusError && <Alert severity="error" sx={{ mb: 2 }}>{t(statusError)}</Alert>}
          {newStatus.startsWith('REJECTED') && (
            <>
              <ReasonSuggestions
                recent={recentReasons}
                candidates={reasonCandidates}
                onPick={reason => setStatusReason(reason)}
                testId="status-reason-suggestions"
              />
              <TextField label={t("Lý do loại hồ sơ")} required fullWidth multiline minRows={2} value={statusReason}
                onChange={e => setStatusReason(e.target.value)} inputProps={{ maxLength: 1000 }} sx={{ mb: 2 }} />
            </>
          )}
          <TextField label={t("Ghi chú (tùy chọn)")} fullWidth multiline minRows={2} value={statusNote}
            onChange={e => setStatusNote(e.target.value)} inputProps={{ maxLength: 2000 }} />
        </DialogContent>
        <DialogActions sx={{ p: 2 }}>
          <Button onClick={() => setStatusDialogOpen(false)} disabled={statusSubmitting}>{t("Hủy")}</Button>
          <Button variant="contained" color={newStatus.startsWith('REJECTED') ? 'error' : 'secondary'}
            disabled={statusSubmitting || (newStatus.startsWith('REJECTED') && !statusReason.trim())} onClick={handleStatusUpdate}>
            {statusSubmitting ? t("Đang lưu…") : t("Xác nhận")}
          </Button>
        </DialogActions>
      </Dialog>

      {/* Hoàn tất hồ sơ — một chỗ duy nhất cho ba bước của vòng duyệt liên tục. */}
      <Dialog open={finishOpen} onClose={() => !finishing && setFinishOpen(false)} maxWidth="sm" fullWidth data-testid="finish-dialog">
        <DialogTitle>{t('Hoàn tất hồ sơ này')}</DialogTitle>
        <DialogContent dividers>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
            {t('Ghi nhận việc xác minh, đổi trạng thái nếu cần (đã chọn sẵn đề xuất), rồi chuyển sang hồ sơ tiếp theo.')}
          </Typography>
          {finishError && <Alert severity="error" sx={{ mb: 2 }}>{t(finishError)}</Alert>}

          {!canVerifyCriteria && flaggedCriteria.length > 0 ? (
            <Alert severity="info" sx={{ mb: 2 }} data-testid="finish-no-review-permission">
              {t('Bạn không có quyền xác minh bằng chứng trên hồ sơ này. Các tiêu chí còn lại vẫn chờ HR xác minh.')}
            </Alert>
          ) : flaggedCriteria.length === 0 ? (
            <Alert severity="info" sx={{ mb: 2 }}>{t('Hồ sơ không có tiêu chí nào chờ HR xác minh.')}</Alert>
          ) : pendingResults.length === 0 ? (
            <Alert severity="success" sx={{ mb: 2 }}>{t('Đã xác minh đủ {0} tiêu chí cần kiểm.', flaggedCriteria.length)}</Alert>
          ) : (
            <Box sx={{ mb: 2 }}>
              <Alert severity="warning" sx={{ mb: 1 }} data-testid="finish-pending">
                {t('Còn {0} tiêu chí cần xác minh trước khi hồ sơ rời hàng đợi.', pendingResults.length)}
              </Alert>
              <Box component="ul" sx={{ m: 0, pl: 2.5 }}>
                {pendingResults.map(result => (
                  <li key={result.criterion_id}><Typography variant="body2">{result.criterion_name}</Typography></li>
                ))}
              </Box>
              {/* Cam kết nằm ngay trên nút chính: bấm nút là chính lời cam kết,
                  nên không còn ô đánh dấu phải bấm thêm. Vẫn là một hành động
                  rõ ràng của HR, không tự động coi "đã mở hộp thoại" là "đã kiểm". */}
              <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }} data-testid="finish-attest-note">
                {t('Nút bên dưới là xác nhận của bạn: đã đối chiếu {0} tiêu chí trên với CV và trích dẫn là đúng.', pendingResults.length)}
              </Typography>
            </Box>
          )}

          {canUpdateStatus ? (
            <>
              <Typography variant="subtitle2" sx={{ mt: 1, mb: 1 }}>{t('Trạng thái hồ sơ')}</Typography>
              <FormControl fullWidth size="small" sx={{ mb: suggestionText[finishSuggestion.reason] ? 1 : 2 }} data-testid="finish-status">
                <InputLabel id="finish-status-label">{t('Sau khi hoàn tất')}</InputLabel>
                <Select labelId="finish-status-label" label={t('Sau khi hoàn tất')} value={finishStatus}
                  onChange={event => setFinishStatus(event.target.value)}>
                  <MenuItem value="">{t('Giữ nguyên trạng thái')}</MenuItem>
                  {nextStatuses.map(code => (
                    <MenuItem key={code} value={code}>{t(APPLICATION_STATUSES[code].label)}</MenuItem>
                  ))}
                </Select>
              </FormControl>
              {suggestionText[finishSuggestion.reason] && (
                <Typography variant="caption" color="text.secondary" sx={{ display: 'block', mb: 2 }} data-testid="finish-suggestion">
                  {suggestionText[finishSuggestion.reason]}
                </Typography>
              )}
              {finishStatus.startsWith('REJECTED') && (
                <>
                  <ReasonSuggestions
                    recent={recentReasons}
                    candidates={reasonCandidates}
                    onPick={reason => setFinishReason(reason)}
                    testId="finish-reason-suggestions"
                  />
                  <TextField label={t('Lý do loại hồ sơ')} required fullWidth multiline minRows={2} value={finishReason}
                    onChange={event => setFinishReason(event.target.value)} inputProps={{ maxLength: 1000 }} sx={{ mb: 2 }} />
                </>
              )}
              {finishStatus && finishStatus !== application.application_status && (
                <TextField label={t('Ghi chú (tùy chọn)')} fullWidth multiline minRows={2} value={finishNote}
                  onChange={event => setFinishNote(event.target.value)} inputProps={{ maxLength: 2000 }} sx={{ mb: 2 }} />
              )}
            </>
          ) : (
            <Alert severity="info" sx={{ mt: 1, mb: 2 }} data-testid="finish-no-status-permission">
              {t('Bạn chỉ có quyền xác minh bằng chứng; hồ sơ giữ nguyên trạng thái sau khi hoàn tất.')}
            </Alert>
          )}

          {nextApplicantId ? (
            <FormControlLabel
              control={<Checkbox checked={finishAdvance} onChange={event => setFinishAdvance(event.target.checked)} />}
              label={<Typography variant="body2">{t('Chuyển sang hồ sơ tiếp theo trong hàng đợi')}</Typography>}
            />
          ) : (
            <Typography variant="body2" color="text.secondary">{t('Đây là hồ sơ cuối trong hàng đợi; hoàn tất sẽ quay lại danh sách.')}</Typography>
          )}
        </DialogContent>
        <DialogActions sx={{ p: 2 }}>
          <Button onClick={() => setFinishOpen(false)} disabled={finishing}>{t('Hủy')}</Button>
          <Button variant="contained" color="secondary" startIcon={<CheckCircleOutlineIcon />} onClick={handleFinish}
            disabled={finishing || finishBlocked} data-testid="finish-confirm">
            {finishing
              ? t('Đang hoàn tất…')
              : pendingResults.length > 0
                ? t('Xác nhận đã kiểm {0} tiêu chí và hoàn tất', pendingResults.length)
                : t('Hoàn tất')}
          </Button>
        </DialogActions>
      </Dialog>
      <ActionFeedback
        success={success ? 'Đã cập nhật trạng thái hồ sơ' : reprocessNotice ? 'Đã đưa CV vào hàng đợi xử lý lại.' : completedNotice ? 'Đã xử lý xong hồ sơ trước. Đang xem hồ sơ tiếp theo.' : null}
        onSuccessClose={() => { setSuccess(false); setReprocessNotice(false); setCompletedNotice(false); }}
      />
    </Box>
  );
}
