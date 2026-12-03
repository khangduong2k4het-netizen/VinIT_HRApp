'use client';

/** Whether optional candidate accounts are on, and the signed-in candidate if any. */
import { useEffect, useState } from 'react';
import { accountsEnabled, fetchMe, type CandidateProfile } from '@/lib/candidateAccount';

export function useCandidateAccount() {
  const [accountsOn, setAccountsOn] = useState(false);
  const [candidate, setCandidate] = useState<CandidateProfile | null>(null);
  useEffect(() => {
    accountsEnabled().then(async on => { setAccountsOn(on); if (on) setCandidate(await fetchMe()); });
  }, []);
  return { accountsOn, candidate };
}
