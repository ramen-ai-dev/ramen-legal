interface NonAdvisoryBannerProps {
  notice: string;
}

export function NonAdvisoryBanner({ notice }: NonAdvisoryBannerProps) {
  return (
    <aside className="non-advisory-banner" role="note" aria-label="Pre-filing safety notice">
      {notice}
    </aside>
  );
}
