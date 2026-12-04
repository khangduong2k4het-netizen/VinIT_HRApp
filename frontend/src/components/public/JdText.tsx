'use client';

import * as React from 'react';
import { Box, Typography } from '@mui/material';
import { parseJdBlocks } from '@/lib/publicApply';

/** Job-description text laid out as headings, bullet lists and paragraphs. Plain text only. */
export default function JdText({ text, body2 = false }: { text: string; body2?: boolean }) {
  const blocks = React.useMemo(() => parseJdBlocks(text), [text]);
  const variant = body2 ? 'body2' : 'body1';
  return (
    <Box sx={{ color: '#1E293B' }}>
      {blocks.map((block, index) => {
        if (block.type === 'heading') {
          return <Typography key={index} component="h4" sx={{ fontWeight: 700, color: 'primary.main', fontSize: 15, mt: index === 0 ? 0 : 2.25, mb: 0.75 }}>{block.text}</Typography>;
        }
        if (block.type === 'bullets') {
          return (
            <Box key={index} component="ul" sx={{ m: 0, mb: 1.25, pl: 2.75, '& li': { mb: 0.5, lineHeight: 1.7 } }}>
              {block.items.map((item, i) => <Typography key={i} component="li" variant={variant}>{item}</Typography>)}
            </Box>
          );
        }
        return <Typography key={index} variant={variant} sx={{ lineHeight: 1.75, mb: 1.25 }}>{block.text}</Typography>;
      })}
    </Box>
  );
}
