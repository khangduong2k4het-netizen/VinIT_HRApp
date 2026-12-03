import type { ReactNode } from 'react';
import { Box } from '@mui/material';

export const TAB_SLUGS = ['criteria', 'applications', 'shortlist', 'jd', 'history'] as const;

/** Index of the tab named in `?tab=`, or null. */
export const tabFromSlug = (slug: string | null) => {
  const index = (TAB_SLUGS as readonly string[]).indexOf(slug || '');
  return index >= 0 ? index : null;
};

export default function TabPanel({ children, value, index }: { children?: ReactNode; index: number; value: number }) {
  return (
    <div role="tabpanel" hidden={value !== index} id={`position-tabpanel-${index}`}>
      {value === index && <Box sx={{ py: 3 }}>{children}</Box>}
    </div>
  );
}
