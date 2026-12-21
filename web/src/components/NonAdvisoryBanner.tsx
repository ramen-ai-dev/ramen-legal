interface NonAdvisoryBannerProps {
  notice: string;
}

export function NonAdvisoryBanner({ notice }: NonAdvisoryBannerProps) {
  return (
    <aside className="non-advisory-banner" role="note" aria-label="Non-advisory governance notice">
      <strong>Non-Advisory Legal-Operations Governance:</strong> {notice}
    </aside>
  );
}
