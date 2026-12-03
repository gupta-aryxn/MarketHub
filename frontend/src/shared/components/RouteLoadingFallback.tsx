export function RouteLoadingFallback({ message = 'Loading MarketHub…' }: { message?: string }) {
  return (
    <div
      role="status"
      style={{
        minHeight: '50vh',
        display: 'grid',
        placeItems: 'center',
        color: 'var(--text-muted, #6C727A)',
      }}
    >
      <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '1rem' }}>
        <div
          style={{
            width: '36px',
            height: '36px',
            border: '3px solid rgba(200, 241, 105, 0.2)',
            borderTopColor: '#C8F169',
            borderRadius: '50%',
            animation: 'spin 0.8s linear infinite',
          }}
        />
        <span>{message}</span>
      </div>
    </div>
  )
}

