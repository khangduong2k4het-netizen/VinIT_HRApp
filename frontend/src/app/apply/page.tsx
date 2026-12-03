'use client';

/**
 * Public careers page (plan 6.5 split): listing with search and filters, one role with the apply form, and the
 * confirmation after applying. Positions, filters and the URL-synced open role live in hooks/usePositionBrowser.ts;
 * each block of the page is in _components/.
 */
import { useState } from 'react';
import { Box, Container } from '@mui/material';
import { ApplyFaq, ApplyFooter, HiringProcess, WhyVinUni } from '@/components/public/ApplySections';
import type { PublicPosition } from '@/lib/publicApply';
import { usePositionBrowser } from './hooks/usePositionBrowser';
import { useCandidateAccount } from './hooks/useCandidateAccount';
import ApplyHeader from './_components/ApplyHeader';
import ApplyHero from './_components/ApplyHero';
import ApplicationReceived from './_components/ApplicationReceived';
import JobDetail from './_components/JobDetail';
import ApplyForm from './_components/ApplyForm';
import PositionListing from './_components/PositionListing';

export default function ApplyPage() {
  const [done, setDone] = useState(false);
  const [withdrawalToken, setWithdrawalToken] = useState<string | null>(null);
  const { accountsOn, candidate } = useCandidateAccount();
  const browser = usePositionBrowser(() => setDone(false));
  const { selected, openPosition } = browser;

  /** Leave the confirmation (if shown) and open a role, or the list when `position` is null. */
  const startOver = (position: PublicPosition | null) => {
    setDone(false);
    setWithdrawalToken(null);
    openPosition(position);
  };

  // Header navigation: scroll to a block of the listing page (going back to the list first when a role is open).
  const goToSection = (id: string) => {
    const scroll = () => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    if (selected || done) {
      startOver(null);
      window.setTimeout(scroll, 150);
    } else {
      scroll();
    }
  };

  return (
    <Box sx={{ minHeight: '100vh', bgcolor: 'background.default', display: 'flex', flexDirection: 'column' }}>
      <ApplyHeader accountsOn={accountsOn} candidate={candidate} onHome={() => startOver(null)} onNavigate={goToSection} />

      {/* Hero with integrated search and live stats (position listing only) */}
      {!selected && !done && <ApplyHero browser={browser} accountsOn={accountsOn} candidate={candidate} />}

      <Container id="vi-tri" maxWidth="lg" sx={{ py: { xs: 3, md: 4.5 }, flexGrow: 1, scrollMarginTop: 76 }}>
        {done ? (
          <ApplicationReceived
            position={selected}
            withdrawalToken={withdrawalToken}
            sameUnit={browser.sameUnit}
            onOpenPosition={startOver}
            onApplyAnother={() => startOver(null)}
          />
        ) : selected ? (
          <JobDetail
            position={selected}
            detail={browser.detail}
            detailLoading={browser.detailLoading}
            onBack={() => openPosition(null)}
            form={(
              <ApplyForm
                key={selected.code}
                positionCode={selected.code}
                accountsOn={accountsOn}
                candidate={candidate}
                onSubmitted={token => { setWithdrawalToken(token); setDone(true); }}
              />
            )}
          />
        ) : (
          <PositionListing browser={browser} onOpen={openPosition} />
        )}
      </Container>

      {!selected && !done && (
        <>
          <WhyVinUni />
          <HiringProcess />
          <ApplyFaq />
        </>
      )}

      <ApplyFooter accountsOn={accountsOn} />
    </Box>
  );
}
