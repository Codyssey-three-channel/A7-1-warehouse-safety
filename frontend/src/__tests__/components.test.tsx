import { render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { AlertBadge, AuthImage, StatusBadge } from '../components/Common';

describe('T-FE-02 & T-FE-03 Common badges & AuthImage', () => {
  it('renders 3-level AlertBadge labels with dual text cues', () => {
    const { rerender } = render(<AlertBadge level="PRIORITY" />);
    expect(screen.getByText('우선 확인')).toBeInTheDocument();
    rerender(<AlertBadge level="NEEDS_REVIEW" />);
    expect(screen.getByText('확인 필요')).toBeInTheDocument();
    rerender(<AlertBadge level="CAUTION" />);
    expect(screen.getByText('주의')).toBeInTheDocument();
  });

  it('renders Korean StatusBadge labels', () => {
    render(<StatusBadge status="POST_ACTION_PENDING" />);
    expect(screen.getByText('정상 복귀, 사유 입력 대기')).toBeInTheDocument();
  });

  it('renders 90-day expired placeholder when asset returns HTTP 410', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: false,
        status: 410,
      }),
    );
    render(<AuthImage assetId="expired-asset" alt="증빙" />);
    await waitFor(() => {
      expect(screen.getByText(/보관 기간이 지나 지워진 사진/)).toBeInTheDocument();
    });
    vi.unstubAllGlobals();
  });
});
