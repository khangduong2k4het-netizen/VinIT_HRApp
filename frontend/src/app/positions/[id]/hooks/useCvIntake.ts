'use client';

/**
 * The CV batch being collected for upload on the position page (plan 6.5).
 *
 * Kept at page level so the picked files and a running upload survive switching tabs.
 */
import { useState } from 'react';
import { useI18n } from '@/i18n/I18nProvider';
import { applicationsApi } from '@/lib/api';
import { errorMessage } from '@/lib/errors';
import { validateIntakeFiles } from '@/lib/intake';

const sameFile = (a: File, b: File) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;

export function useCvIntake(positionId: string, onStarted: (operationId: string) => Promise<void> | void) {
  const { t } = useI18n();
  const [files, setFiles] = useState<File[]>([]);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const replace = (next: File[]) => {
    setFiles(next);
    setError(validateIntakeFiles(next).batchError);
  };

  // Each pick ADDS to the batch, so HR can collect CVs from several folders.
  // Re-picking the very same file (name, size and timestamp) is ignored.
  const addFiles = (picked: File[]) =>
    replace([...files, ...picked.filter(file => !files.some(existing => sameFile(existing, file)))]);

  const removeFile = (index: number) => replace(files.filter((_, itemIndex) => itemIndex !== index));

  const upload = async () => {
    if (!files.length || error) return;
    try {
      setUploading(true); setProgress(0); setError(null);
      const res = await applicationsApi.uploadBatch(positionId, files, setProgress);
      setFiles([]);
      await onStarted(res.data.operation_id);
    } catch (err: any) {
      setError(errorMessage(err, t("Tải lên không thành công")));
    } finally { setUploading(false); }
  };

  return { files, addFiles, removeFile, upload, uploading, progress, error };
}

export type CvIntake = ReturnType<typeof useCvIntake>;
