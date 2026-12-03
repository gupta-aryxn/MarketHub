import React, { useState, useEffect, useMemo } from 'react';
import type { SellerInquiryItem } from '../../types';
import { SellerNotification } from '../notifications/SellerNotification';
import { useAutoDismissNotification } from '../../hooks/useAutoDismissNotification';
import { SellerPagination } from '../SellerPagination';
import { formatDate, formatDateTime } from '../../../../shared/utils/date';
import { AIReplyCopilotBar } from './AIReplyCopilotBar';

interface SellerInquiriesTabProps {
  inquiries: SellerInquiryItem[];
  totalInquiries?: number;
  isLoading?: boolean;
  targetFilter?: string | null;
  targetSearch?: string | null;
  onReply: (queryId: number, message: string) => Promise<void>;
  onInquiriesQuery?: (page: number, pageSize: number, status?: string, search?: string) => Promise<void>;
}

export const SellerInquiriesTab: React.FC<SellerInquiriesTabProps> = ({
  inquiries = [],
  totalInquiries,
  isLoading = false,
  targetFilter: initialTargetFilter,
  targetSearch: initialTargetSearch,
  onReply,
  onInquiriesQuery,
}) => {
  const [filterStatus, setFilterStatus] = useState<string>(initialTargetFilter || 'ALL');
  const [searchTerm, setSearchTerm] = useState<string>(initialTargetSearch || '');
  const [debouncedSearchTerm, setDebouncedSearchTerm] = useState<string>(initialTargetSearch || '');
  const [currentPage, setCurrentPage] = useState<number>(1);
  const pageSize = 10;
  const [replyTextMap, setReplyTextMap] = useState<Record<number, string>>({});
  const [submittingId, setSubmittingId] = useState<number | null>(null);
  const [replyError, setReplyError] = useState<{ id: number; msg: string } | null>(null);
  const { notification, showSuccess, showError, clearNotification } = useAutoDismissNotification(3000);

  // Debounce search input by 300ms
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearchTerm(searchTerm);
    }, 300);
    return () => clearTimeout(timer);
  }, [searchTerm]);

  // Sync with external target filter navigation during render
  const normalizedTargetFilter = initialTargetFilter || null;
  const [prevTargetFilter, setPrevTargetFilter] = useState<string | null>(normalizedTargetFilter);
  if (normalizedTargetFilter !== prevTargetFilter) {
    setPrevTargetFilter(normalizedTargetFilter);
    setFilterStatus(normalizedTargetFilter || 'ALL');
    setCurrentPage(1);
  }

  // Sync with external target search navigation during render
  const normalizedTargetSearch = initialTargetSearch || null;
  const [prevTargetSearch, setPrevTargetSearch] = useState<string | null>(normalizedTargetSearch);
  if (normalizedTargetSearch !== prevTargetSearch) {
    setPrevTargetSearch(normalizedTargetSearch);
    setSearchTerm(normalizedTargetSearch || '');
    setDebouncedSearchTerm(normalizedTargetSearch || '');
    setCurrentPage(1);
  }

  // Trigger server-side query when status, search, or pagination changes
  useEffect(() => {
    if (onInquiriesQuery) {
      void onInquiriesQuery(currentPage, pageSize, filterStatus, debouncedSearchTerm);
    }
  }, [onInquiriesQuery, currentPage, pageSize, filterStatus, debouncedSearchTerm]);

  const isUnanswered = (inq: SellerInquiryItem) =>
    inq.status?.toUpperCase() !== 'RESOLVED' && (!inq.replies || inq.replies.length === 0);

  const unansweredCount = useMemo(
    () => inquiries.filter(isUnanswered).length,
    [inquiries]
  );

  const filteredInquiries = useMemo(() => {
    if (onInquiriesQuery) return inquiries;
    return inquiries.filter((inq) => {
      if (filterStatus === 'UNANSWERED') {
        if (!isUnanswered(inq)) return false;
      } else if (filterStatus !== 'ALL' && inq.status?.toUpperCase() !== filterStatus) {
        return false;
      }
      if (searchTerm.trim()) {
        const q = searchTerm.toLowerCase();
        const subMatch = inq.subject?.toLowerCase().includes(q);
        const msgText = inq.message || inq.question || '';
        const msgMatch = msgText.toLowerCase().includes(q);
        const prodTitle = inq.product_title || inq.product_name || '';
        const prodMatch = prodTitle.toLowerCase().includes(q);
        const userName = inq.user_name || inq.customer_name || inq.customer_email || '';
        const userMatch = userName.toLowerCase().includes(q);
        if (!subMatch && !msgMatch && !prodMatch && !userMatch) return false;
      }
      return true;
    });
  }, [onInquiriesQuery, inquiries, filterStatus, searchTerm]);

  const totalCount = onInquiriesQuery ? (totalInquiries ?? inquiries.length) : filteredInquiries.length;

  const handleReplyChange = (id: number, text: string) => {
    setReplyTextMap((prev) => ({ ...prev, [id]: text }));
    if (replyError && replyError.id === id) {
      setReplyError(null);
    }
  };

  const handleSubmitReply = async (id: number) => {
    const text = replyTextMap[id]?.trim();
    if (!text) return;
    setSubmittingId(id);
    setReplyError(null);
    try {
      await onReply(id, text);
      showSuccess('Response posted successfully to product inquiry.');
      setReplyTextMap((prev) => ({ ...prev, [id]: '' }));
      if (onInquiriesQuery) {
        await onInquiriesQuery(currentPage, pageSize, filterStatus, debouncedSearchTerm);
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to post reply';
      setReplyError({ id, msg });
      showError(msg);
    } finally {
      setSubmittingId(null);
    }
  };

  const pagedInquiries = useMemo(() => {
    if (onInquiriesQuery) return inquiries;
    const startIndex = (currentPage - 1) * pageSize;
    return filteredInquiries.slice(startIndex, startIndex + pageSize);
  }, [onInquiriesQuery, inquiries, filteredInquiries, currentPage, pageSize]);

  return (
    <div className="seller-tab-content">
      <SellerNotification
        message={notification?.message}
        type={notification?.type}
        onClose={clearNotification}
      />
      {/* Header bar */}
      <div className="seller-tab-header">
        <div>
          <h2 className="seller-tab-title">Product Inquiries ({totalCount})</h2>
          <p className="seller-tab-subtitle">
            Customer questions regarding your products. Verified responses appear publicly on the Product Detail Page.
          </p>
        </div>
      </div>

      {/* Filter and search toolbar */}
      <div className="seller-toolbar" style={{ display: 'flex', gap: '1rem', flexWrap: 'wrap', marginBottom: '1.5rem' }}>
        <input
          type="text"
          className="seller-search-input"
          placeholder="Search by question, product, or buyer..."
          value={searchTerm}
          onChange={(e) => {
            setSearchTerm(e.target.value);
            setCurrentPage(1);
          }}
          style={{ flex: 1, minWidth: '220px', padding: '0.6rem 0.9rem', borderRadius: '8px', border: '1px solid var(--border-subtle, #e2e8f0)' }}
        />
        <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
          {[
            { id: 'ALL', label: 'All Inquiries' },
            { id: 'UNANSWERED', label: `Unanswered (${unansweredCount})`, highlight: unansweredCount > 0 },
            { id: 'OPEN', label: 'Open' },
            { id: 'RESOLVED', label: 'Resolved' },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              className={`seller-btn ${filterStatus === tab.id ? 'seller-btn-primary' : 'seller-btn-secondary'}`}
              style={{
                padding: '0.5rem 1rem',
                fontSize: '0.85rem',
                ...(tab.highlight && filterStatus !== tab.id
                  ? { borderColor: 'var(--status-warning-border, #F59E0B)', color: 'var(--status-warning-text, #D97706)' }
                  : {}),
              }}
              onClick={() => {
                setFilterStatus(tab.id);
                setCurrentPage(1);
              }}
            >
              {tab.label}
            </button>
          ))}
        </div>
      </div>

      {/* Loading state */}
      {isLoading ? (
        <div className="seller-loading-state" style={{ minHeight: '300px' }}>
          <div className="seller-spinner" />
          <p>Loading product inquiries...</p>
        </div>
      ) : filteredInquiries.length === 0 ? (
        <div className="seller-empty-state" style={{ padding: '3rem', textAlign: 'center' }}>
          <div style={{ display: 'flex', justifyContent: 'center', marginBottom: '0.75rem', color: 'var(--text-muted)' }}>
            <svg width="32" height="32" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5">
              <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
            </svg>
          </div>
          <h3 style={{ fontSize: '1.1rem', fontWeight: 600, margin: '0 0 0.5rem 0', color: 'var(--text-primary)' }}>No Inquiries Found</h3>
          <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem', maxWidth: '420px', margin: '0 auto' }}>
            {searchTerm || filterStatus !== 'ALL'
              ? 'No product inquiries match your filter criteria.'
              : 'You have not received any product inquiries from customers yet.'}
          </p>
        </div>
      ) : (
        <>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
          {pagedInquiries.map((inq) => {
            const replies = inq.replies || [];
            const isSubmitting = submittingId === inq.id;
            const currentReplyText = replyTextMap[inq.id] || '';
            const productHeading = inq.product_title || inq.product_name;
            const buyerIdentifier = inq.user_name || inq.customer_name || 'Anonymous Buyer';
            const questionText = inq.message || inq.question || '';

            return (
              <div key={inq.id} className="seller-card" style={{ margin: 0, padding: '1.4rem' }}>
                {/* Inquiry Header */}
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: '0.5rem', marginBottom: '0.8rem' }}>
                  <div>
                    <span className="status-pill neutral" style={{ fontSize: '0.75rem', fontWeight: 700 }}>
                      Product {inq.product_id}
                    </span>
                    {productHeading && (
                      <span style={{ marginLeft: '0.6rem', fontWeight: 600, fontSize: '0.95rem', color: 'var(--text-primary)' }}>
                        {productHeading}
                      </span>
                    )}
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: '0.6rem' }}>
                    <span className={`status-pill ${inq.status?.toUpperCase() === 'RESOLVED' ? 'success' : 'warning'}`}>
                      {inq.status}
                    </span>
                    {inq.created_at && (
                      <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                        {formatDate(inq.created_at)}
                      </span>
                    )}
                  </div>
                </div>

                {/* Inquiry Message */}
                <div style={{ marginBottom: '1rem' }}>
                  <h4 style={{ margin: '0 0 0.35rem 0', fontSize: '1rem', fontWeight: 600, color: 'var(--text-primary)' }}>
                    {inq.subject}
                  </h4>
                  <p style={{ margin: 0, fontSize: '0.92rem', color: 'var(--text-secondary)', lineHeight: 1.5 }}>
                    {questionText}
                  </p>
                  <div style={{ marginTop: '0.4rem', fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                    Asked by: <strong>{buyerIdentifier}</strong>
                  </div>
                </div>

                {/* Existing Replies List */}
                {replies.length > 0 && (
                  <div style={{ background: 'var(--bg-muted)', borderRadius: '8px', padding: '1rem', marginBottom: '1rem', border: '1px solid var(--border-subtle)' }}>
                    <div style={{ fontSize: '0.78rem', fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase', marginBottom: '0.6rem' }}>
                      Responses ({replies.length})
                    </div>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.6rem' }}>
                      {replies.map((r) => (
                        <div key={r.id} style={{ fontSize: '0.88rem', paddingLeft: '0.75rem', borderLeft: '2px solid var(--color-primary-dark)' }}>
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.2rem' }}>
                            <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                              {r.sender_name || (r.sender_role === 'ADMIN' ? 'MarketHub Admin' : 'Merchant Response')}
                            </span>
                            <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                              {r.created_at ? formatDateTime(r.created_at) : ''}
                            </span>
                          </div>
                          <div style={{ color: 'var(--text-secondary)', whiteSpace: 'pre-wrap' }}>
                            {r.message}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* Reply Form */}
                <div style={{ marginTop: '0.8rem', paddingTop: '0.8rem', borderTop: '1px dashed var(--border-subtle)' }}>
                  <label style={{ display: 'block', fontSize: '0.85rem', fontWeight: 600, marginBottom: '0.4rem', color: 'var(--text-primary)' }}>
                    Respond to this inquiry:
                  </label>
                  <AIReplyCopilotBar
                    targetType="inquiry"
                    targetId={inq.id}
                    defaultTone="professional"
                    existingDraft={currentReplyText}
                    disabled={isSubmitting}
                    onDraftReady={(draft) => handleReplyChange(inq.id, draft)}
                  />
                  <div style={{ display: 'flex', gap: '0.75rem', alignItems: 'flex-start' }}>
                    <textarea
                      rows={2}
                      placeholder="Type official merchant response visible to buyers..."
                      value={currentReplyText}
                      onChange={(e) => handleReplyChange(inq.id, e.target.value)}
                      className="seller-form-textarea"
                      style={{
                        flex: 1,
                        fontSize: '0.88rem',
                        resize: 'vertical',
                      }}
                      disabled={isSubmitting}
                    />
                    <button
                      type="button"
                      className="seller-btn-primary seller-btn-sm"
                      onClick={() => handleSubmitReply(inq.id)}
                      disabled={isSubmitting || !currentReplyText.trim()}
                      style={{ whiteSpace: 'nowrap', padding: '0.6rem 1.1rem', fontSize: '0.85rem' }}
                    >
                      {isSubmitting ? 'Posting...' : 'Post Reply'}
                    </button>
                  </div>
                  {replyError && replyError.id === inq.id && (
                    <div style={{ color: 'var(--status-danger-text, #F87171)', fontSize: '0.82rem', marginTop: '0.4rem' }}>
                      {replyError.msg}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {totalCount > 0 && (
          <SellerPagination
            currentPage={currentPage}
            totalCount={totalCount}
            pageSize={pageSize}
            onPageChange={(page) => setCurrentPage(page)}
            itemLabel="inquiries"
          />
        )}
        </>
      )}
    </div>
  );
};

