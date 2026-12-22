import React, { useState, useEffect, useCallback } from 'react';
import '../../../styles/components/SellerDashboard.css';
import { SellerSidebar } from '../layouts/SellerSidebar';
import { SellerOverviewTab } from '../components/analytics/SellerOverviewTab';
import { SellerProductsTab } from '../components/products/SellerProductsTab';
import { SellerOffersTab } from '../components/products/SellerOffersTab';
import { SellerInventoryTab } from '../components/inventory/SellerInventoryTab';
import { SellerOrdersTab } from '../components/orders/SellerOrdersTab';
import { SellerReturnsTab } from '../components/returns/SellerReturnsTab';
import { SellerRefundsTab } from '../components/returns/SellerRefundsTab';
import { SellerReviewsTab } from '../components/queries/SellerReviewsTab';
import { SellerInquiriesTab } from '../components/queries/SellerInquiriesTab';
import { SellerProfileTab } from '../components/settings/SellerProfileTab';
import { SellerAnalyticsTab } from '../components/analytics/SellerAnalyticsTab';
import { SellerActivityHistoryTab } from '../components/analytics/SellerActivityHistoryTab';
import { SellerNotificationCenter } from '../components/notifications/SellerNotificationCenter';
import { ThemeToggle } from '../../../shared/components/ThemeToggle';
import { API_BASE_URL } from '../../../shared/constants/auth';
import { useServerEvents } from '../../../shared/hooks/useServerEvents';

import type { AuthUser } from '../../../shared/types/auth';
import type {
  SellerActiveTab,
  SellerNavigateOptions,
  SellerOverviewStats,
  SellerCategory,
  SellerProduct,
  InventoryItem,
  SellerOrderItem,
  SellerReturnItem,
  SellerRefundItem,
  SellerShopProfile,
  ProductCreatePayload,
  ProductUpdatePayload,
  InventoryAdjustmentPayload,
  FulfillmentUpdatePayload,
  ReturnReviewPayload,
  PickupSchedulePayload,
  PickupStatusPayload,
  ReturnInspectionPayload,
  ReplacementDispatchPayload,
  RefundReviewPayload,
  UpdateSellerProfilePayload,
  SellerApplicationStatusResponse,
  CustomerReviewItem,
  SellerReviewsSummary,
  SellerInquiryItem,
  SellerInventoryResponse
} from '../types';

import {
  getSellerOverviewStats,
  getSellerCategories,
  getSellerProducts,
  createSellerProduct,
  updateSellerProduct,
  deleteSellerProduct,
  getSellerInventory,
  adjustInventory,
  getSellerOrders,
  updateOrderFulfillment,
  getSellerReturns,
  reviewReturnRequest,
  scheduleReturnPickup,
  updateReturnPickupStatus,
  inspectReturn,
  dispatchReplacement,
  getSellerRefunds,
  reviewRefundRequest,
  getSellerReviews,
  replyToSellerReview,
  getSellerInquiries,
  replyToSellerInquiry,
  getSellerProfile,
  updateSellerProfile,
  getSellerApplicationStatus
} from '../services/sellerService';
import { formatDate } from '../../../shared/utils/date';

export interface SellerDashboardProps {
  currentUser: AuthUser;
  applicationStatusOnly?: boolean;
  onApproved?: () => void;
  onLogout: () => void;
  onResumeApplication?: () => void;
  onReapply?: () => void;
}

export const SellerDashboard: React.FC<SellerDashboardProps> = ({
  currentUser,
  applicationStatusOnly = false,
  onApproved,
  onLogout,
  onResumeApplication,
  onReapply,
}) => {
  // Application Status State for Restricted Shell
  const [appStatus, setAppStatus] = useState<SellerApplicationStatusResponse | null>(null);

  const isRestrictedApplicant =
    currentUser.role?.toUpperCase() !== 'ADMIN' &&
    ((appStatus && appStatus.has_applied && ['DRAFT', 'PENDING', 'REJECTED'].includes(appStatus.status || '')) ||
      (!appStatus &&
        Boolean(currentUser.has_seller_application) &&
        ['DRAFT', 'PENDING', 'REJECTED'].includes(currentUser.seller_application_status?.toUpperCase() || '')));

  const isApprovedSeller =
    currentUser.role?.toUpperCase() === 'ADMIN' ||
    (currentUser.role?.toUpperCase() === 'SELLER' && !isRestrictedApplicant);

  const [activeTab, setActiveTab] = useState<SellerActiveTab>('overview');
  const [returnsSubTab, setReturnsSubTab] = useState<'returns' | 'refunds'>('returns');
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(() => isApprovedSeller);
  const [error, setError] = useState<string | null>(null);

  const [isCheckingStatus, setIsCheckingStatus] = useState<boolean>(
    () =>
      currentUser.role?.toUpperCase() !== 'ADMIN' &&
      Boolean(currentUser.has_seller_application) &&
      currentUser.seller_application_status !== 'APPROVED'
  );

  // Real-time ticking state for accurate countdown calculation
  const [currentTime, setCurrentTime] = useState<Date>(() => new Date());

  // Check seller application status on mount
  useEffect(() => {
    let isMounted = true;
    getSellerApplicationStatus()
      .then((statusData) => {
        if (!isMounted) return;
        setAppStatus(statusData);
        setIsCheckingStatus(false);
      })
      .catch(() => {
        if (!isMounted) return;
        setIsCheckingStatus(false);
      });

    return () => {
      isMounted = false;
    };
  }, []);

  useEffect(() => {
    if (applicationStatusOnly && appStatus?.status === 'APPROVED') {
      onApproved?.();
    }
  }, [applicationStatusOnly, appStatus?.status, onApproved]);

  // Tick timer every 10 seconds when application is REJECTED
  useEffect(() => {
    if (appStatus?.status !== 'REJECTED') return;

    const interval = setInterval(() => {
      setCurrentTime(new Date());
    }, 10000);

    return () => clearInterval(interval);
  }, [appStatus?.status]);

  // Derived real-time cooldown calculations
  const eligibleDate = appStatus?.reapply_available_at ? new Date(appStatus.reapply_available_at) : null;
  const isCooldownExpired = eligibleDate ? currentTime.getTime() >= eligibleDate.getTime() : false;
  const canReapply = Boolean(appStatus?.can_reapply || isCooldownExpired);

  let daysRemaining = 0;
  if (eligibleDate && !canReapply) {
    const diffMs = eligibleDate.getTime() - currentTime.getTime();
    if (diffMs > 0) {
      daysRemaining = Math.max(1, Math.ceil(diffMs / (1000 * 60 * 60 * 24)));
    }
  } else if (!canReapply && typeof appStatus?.days_remaining === 'number') {
    daysRemaining = Math.max(0, appStatus.days_remaining);
  }

  // Auto-refresh authoritative status from backend if client timer detects cooldown just expired
  useEffect(() => {
    if (appStatus?.status === 'REJECTED' && !appStatus?.can_reapply && isCooldownExpired) {
      getSellerApplicationStatus().then(setAppStatus).catch(() => { });
    }
  }, [isCooldownExpired, appStatus?.status, appStatus?.can_reapply]);

  const handleReapplyClick = () => {
    if (onReapply) {
      onReapply();
    } else if (onResumeApplication) {
      onResumeApplication();
    }
  };

  // Core Data States
  const [overviewStats, setOverviewStats] = useState<SellerOverviewStats | null>(null);
  const [categories, setCategories] = useState<SellerCategory[]>([]);
  const [products, setProducts] = useState<SellerProduct[]>([]);
  const [totalProducts, setTotalProducts] = useState<number>(0);
  const [inventory, setInventory] = useState<InventoryItem[]>([]);
  const [inventoryMeta, setInventoryMeta] = useState<SellerInventoryResponse | null>(null);
  const [orders, setOrders] = useState<SellerOrderItem[]>([]);
  const [totalOrders, setTotalOrders] = useState<number>(0);
  const [returns, setReturns] = useState<SellerReturnItem[]>([]);
  const [totalReturns, setTotalReturns] = useState<number>(0);
  const [refunds, setRefunds] = useState<SellerRefundItem[]>([]);
  const [totalRefunds, setTotalRefunds] = useState<number>(0);
  const [reviews, setReviews] = useState<CustomerReviewItem[]>([]);
  const [totalReviews, setTotalReviews] = useState<number>(0);
  const [reviewsSummary, setReviewsSummary] = useState<SellerReviewsSummary | null>(null);
  const [inquiries, setInquiries] = useState<SellerInquiryItem[]>([]);
  const [totalInquiries, setTotalInquiries] = useState<number>(0);
  const [profile, setProfile] = useState<SellerShopProfile | null>(null);

  // Target navigation filter states for deep linking
  const [ordersTargetStatus, setOrdersTargetStatus] = useState<string | null>(null);
  const [ordersTargetPaymentStatus, setOrdersTargetPaymentStatus] = useState<string | null>(null);
  const [ordersTargetSearch, setOrdersTargetSearch] = useState<string | null>(null);
  const [ordersTargetStartDate, setOrdersTargetStartDate] = useState<string | null>(null);
  const [ordersTargetEndDate, setOrdersTargetEndDate] = useState<string | null>(null);
  const [ordersNavTimestamp, setOrdersNavTimestamp] = useState<number>(0);
  const [analyticsTargetSubTab, setAnalyticsTargetSubTab] = useState<'overview' | 'profitability' | 'demand' | 'shipping' | 'customers' | null>(null);
  const [inventoryTargetFilter, setInventoryTargetFilter] = useState<'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK' | null>(null);
  const [inventoryTargetSearch, setInventoryTargetSearch] = useState<string | null>(null);
  const [productsTargetStatus, setProductsTargetStatus] = useState<'ALL' | 'ACTIVE' | 'INACTIVE' | null>(null);
  const [productsTargetSearch, setProductsTargetSearch] = useState<string | null>(null);
  const [inquiriesTargetFilter, setInquiriesTargetFilter] = useState<string | null>(null);
  const [inquiriesTargetSearch, setInquiriesTargetSearch] = useState<string | null>(null);
  const [returnsTargetStatus, setReturnsTargetStatus] = useState<string | null>(null);
  const [refundsTargetStatus, setRefundsTargetStatus] = useState<string | null>(null);

  // Add Product modal state controlled by header or overview button
  const [isAddModalOpen, setIsAddModalOpen] = useState<boolean>(false);

  // Refresh dashboard metrics (only refetches static data like categories and profile when necessary)
  const loadDashboardData = useCallback(async (quiet = false) => {
    if (!quiet) setIsLoading(true);
    setError(null);

    try {
      const statsData = await getSellerOverviewStats().catch(() => null);
      if (statsData) setOverviewStats(statsData);

      // Only re-fetch categories and profile if full reload is requested
      if (!quiet) {
        const [catsData, profileData] = await Promise.all([
          getSellerCategories().catch(() => []),
          getSellerProfile().catch(() => null)
        ]);
        if (catsData.length > 0) setCategories(catsData);
        if (profileData) setProfile(profileData);
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : 'Failed to load seller metrics';
      setError(msg);
    } finally {
      if (!quiet) setIsLoading(false);
    }
  }, []);

  useServerEvents({
    url: `${API_BASE_URL}/api/seller/events/stream`,
    enabled: currentUser?.role?.toUpperCase() === 'SELLER',
    onEvent: (ev) => {
      if (
        ev.event === 'notification.created' ||
        ev.event === 'order.item_updated' ||
        ev.event === 'return.updated'
      ) {
        void loadDashboardData(true);
      }
    },
  });

  const loadInventoryPage = useCallback(async (
    page = 1,
    search = '',
    stockStatus: 'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK' = 'ALL'
  ) => {
    setIsLoading(true);
    try {
      const result = await getSellerInventory(page, 10, search, stockStatus);
      setInventory(result.inventory);
      setInventoryMeta(result);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load inventory.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loadOrdersPage = useCallback(async (
    page = 1,
    status = 'ALL',
    search = '',
    paymentStatus = 'ALL',
    startDate?: string | null,
    endDate?: string | null
  ) => {
    setIsLoading(true);
    try {
      const limit = 10;
      const offset = (page - 1) * limit;
      const res = await getSellerOrders(
        status === 'ALL' ? undefined : status,
        search.trim() ? search.trim() : undefined,
        limit,
        offset,
        paymentStatus === 'ALL' ? undefined : paymentStatus,
        startDate || undefined,
        endDate || undefined
      );
      setOrders(res.orders);
      setTotalOrders(res.total);
      setError(null);
    } catch (err: unknown) {
      console.error('Failed to load orders:', err);
      setError(err instanceof Error ? err.message : 'Failed to load orders.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loadReturnsPage = useCallback(async (
    page = 1,
    status = 'ALL',
    requestType = 'ALL'
  ) => {
    setIsLoading(true);
    try {
      const limit = 10;
      const offset = (page - 1) * limit;
      const res = await getSellerReturns(
        status === 'ALL' ? undefined : status,
        requestType === 'ALL' ? undefined : requestType,
        limit,
        offset
      );
      setReturns(res.returns);
      setTotalReturns(res.total);
      setError(null);
    } catch (err: unknown) {
      console.error('Failed to load returns:', err);
      setError(err instanceof Error ? err.message : 'Failed to load returns.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loadReviewsPage = useCallback(async (
    page = 1,
    rating?: number | 'ALL',
    search?: string
  ) => {
    setIsLoading(true);
    try {
      const limit = 10;
      const offset = (page - 1) * limit;
      const res = await getSellerReviews(
        rating === 'ALL' || rating === undefined ? undefined : rating,
        search?.trim() ? search.trim() : undefined,
        limit,
        offset
      );
      setReviews(res.reviews);
      setTotalReviews(res.total);
      if (res.summary) setReviewsSummary(res.summary);
      setError(null);
    } catch (err: unknown) {
      console.error('Failed to load reviews:', err);
      setError(err instanceof Error ? err.message : 'Failed to load reviews.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loadProductsPage = useCallback(async (
    page = 1,
    pageSize = 10,
    categoryId?: number,
    status: 'ALL' | 'ACTIVE' | 'INACTIVE' = 'ALL',
    search = ''
  ) => {
    setIsLoading(true);
    try {
      const offset = (page - 1) * pageSize;
      const isActiveParam = status === 'ALL' ? undefined : status === 'ACTIVE';
      const res = await getSellerProducts(
        categoryId,
        isActiveParam,
        search.trim() ? search.trim() : undefined,
        pageSize,
        offset
      );
      setProducts(res.products);
      setTotalProducts(res.total);
      setError(null);
    } catch (err: unknown) {
      console.error('Failed to load products:', err);
      setError(err instanceof Error ? err.message : 'Failed to load products.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loadRefundsPage = useCallback(async (
    page = 1,
    pageSize = 10,
    status = 'ALL'
  ) => {
    setIsLoading(true);
    try {
      const offset = (page - 1) * pageSize;
      const res = await getSellerRefunds(
        status === 'ALL' ? undefined : status,
        pageSize,
        offset
      );
      setRefunds(res.refunds);
      setTotalRefunds(res.total);
      setError(null);
    } catch (err: unknown) {
      console.error('Failed to load refunds:', err);
      setError(err instanceof Error ? err.message : 'Failed to load refunds.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  const loadInquiriesPage = useCallback(async (
    page = 1,
    pageSize = 10,
    status = 'ALL',
    search = ''
  ) => {
    setIsLoading(true);
    try {
      const offset = (page - 1) * pageSize;
      const res = await getSellerInquiries(
        status === 'ALL' ? undefined : status,
        pageSize,
        offset,
        search.trim() ? search.trim() : undefined
      );
      setInquiries(res.inquiries);
      setTotalInquiries(res.total);
      setError(null);
    } catch (err: unknown) {
      console.error('Failed to load inquiries:', err);
      setError(err instanceof Error ? err.message : 'Failed to load inquiries.');
    } finally {
      setIsLoading(false);
    }
  }, []);

  // Lazy tab loaders
  const loadTabSpecificData = useCallback(async (tab: SellerActiveTab) => {
    try {
      switch (tab) {
        case 'analytics': {
          // Analytics tab manages its own internal data fetching with period selection
          break;
        }
        case 'products': {
          await loadProductsPage(1, 10, undefined, 'ALL', '');
          break;
        }
        case 'inventory': {
          await loadInventoryPage(1, '', 'ALL');
          break;
        }
        case 'orders': {
          await loadOrdersPage(1, 'ALL', '');
          break;
        }
        case 'returns': {
          await loadReturnsPage(1, 'ALL', 'ALL');
          break;
        }
        case 'refunds': {
          await loadRefundsPage(1, 10, 'ALL');
          break;
        }
        case 'reviews': {
          await loadReviewsPage(1, 'ALL', '');
          break;
        }
        case 'inquiries': {
          await loadInquiriesPage(1, 10, 'ALL', '');
          break;
        }
        case 'profile': {
          const profData = await getSellerProfile();
          setProfile(profData);
          break;
        }
        case 'activity': {
          // Store Activity Log tab manages its own internal data fetching
          break;
        }
        case 'overview':
        default: {
          const [stats, cats, prof] = await Promise.all([
            getSellerOverviewStats().catch(() => null),
            getSellerCategories().catch(() => []),
            getSellerProfile().catch(() => null)
          ]);
          if (stats) setOverviewStats(stats);
          setCategories(cats);
          if (prof) setProfile(prof);
          break;
        }
      }
    } catch (err: unknown) {
      console.error(`Error loading data for tab ${tab}:`, err);
    }
  }, [loadOrdersPage, loadReturnsPage, loadReviewsPage, loadProductsPage, loadRefundsPage, loadInquiriesPage, loadInventoryPage]);

  // Initial load on mount (only for approved sellers)
  useEffect(() => {
    if (applicationStatusOnly || !isApprovedSeller) return;
    let isMounted = true;
    Promise.all([
      getSellerOverviewStats().catch(() => null),
      getSellerCategories().catch(() => []),
      getSellerProfile().catch(() => null)
    ])
      .then(([statsData, catsData, profileData]) => {
        if (!isMounted) return;
        if (statsData) setOverviewStats(statsData);
        setCategories(catsData);
        if (profileData) setProfile(profileData);
        setIsLoading(false);
      })
      .catch((err: unknown) => {
        if (!isMounted) return;
        const msg = err instanceof Error ? err.message : 'Failed to load seller dashboard';
        setError(msg);
        setIsLoading(false);
      });

    return () => {
      isMounted = false;
    };
  }, [applicationStatusOnly, isApprovedSeller]);

  // When switching tabs, load corresponding tab data
  const handleSelectTab = (tab: SellerActiveTab, options?: SellerNavigateOptions) => {
    setActiveTab(tab);
    setIsMobileSidebarOpen(false);

    if (options?.subTab) {
      setReturnsSubTab(options.subTab);
    }
    if (tab === 'returns' || tab === 'refunds') {
      if (options?.subTab === 'refunds' || tab === 'refunds') {
        setReturnsSubTab('refunds');
        const refStatus = options?.refundStatus ?? options?.status ?? 'ALL';
        setRefundsTargetStatus(refStatus);
      } else {
        setReturnsSubTab('returns');
        const retStatus = options?.returnStatus ?? options?.status ?? 'ALL';
        setReturnsTargetStatus(retStatus);
      }
    } else if (tab === 'orders') {
      const status = options?.orderStatus ?? options?.status ?? 'ALL';
      const search = options?.search ?? '';
      const paymentStatus = options?.paymentStatus ?? 'ALL';
      const startDate = options?.startDate ?? null;
      const endDate = options?.endDate ?? null;
      setOrdersTargetStatus(status);
      setOrdersTargetSearch(search || null);
      setOrdersTargetPaymentStatus(paymentStatus !== 'ALL' ? paymentStatus : null);
      setOrdersTargetStartDate(startDate);
      setOrdersTargetEndDate(endDate);
      setOrdersNavTimestamp(Date.now());
    } else if (tab === 'analytics') {
      if (options?.analyticsSubTab) {
        setAnalyticsTargetSubTab(options.analyticsSubTab);
      }
    } else if (tab === 'inventory') {
      const stock = options?.stockFilter ?? options?.inventoryStatus ?? (options?.status === 'LOW_STOCK' || options?.status === 'OUT_OF_STOCK' ? options.status : 'ALL');
      const search = options?.search ?? '';
      setInventoryTargetFilter(stock as 'ALL' | 'LOW_STOCK' | 'OUT_OF_STOCK');
      setInventoryTargetSearch(search || null);
    } else if (tab === 'products') {
      const prodStatus = options?.productStatus ?? (options?.status === 'ACTIVE' || options?.status === 'INACTIVE' ? options.status : 'ALL');
      const search = options?.search ?? '';
      setProductsTargetStatus(prodStatus);
      setProductsTargetSearch(search || null);
    } else if (tab === 'inquiries') {
      const inqFilter = options?.inquiryFilter ?? options?.status ?? 'ALL';
      const search = options?.search ?? '';
      setInquiriesTargetFilter(inqFilter);
      setInquiriesTargetSearch(search || null);
    } else if (tab === 'profile') {
      void getSellerProfile().then((profData) => {
        if (profData) setProfile(profData);
      }).catch(() => {});
    } else if (tab === 'overview') {
      void Promise.all([
        getSellerOverviewStats().catch(() => null),
        getSellerCategories().catch(() => []),
        getSellerProfile().catch(() => null)
      ]).then(([stats, cats, prof]) => {
        if (stats) setOverviewStats(stats);
        if (cats && cats.length > 0) setCategories(cats);
        if (prof) setProfile(prof);
      }).catch(() => {});
    }
  };

  // --- HANDLERS ---

  // Product Actions
  const handleCreateProduct = async (payload: ProductCreatePayload): Promise<void> => {
    await createSellerProduct(payload);
    await Promise.all([
      loadTabSpecificData('products'),
      loadDashboardData(true)
    ]);
  };

  const handleUpdateProduct = async (id: number, payload: ProductUpdatePayload): Promise<void> => {
    await updateSellerProduct(id, payload);
    await Promise.all([
      loadTabSpecificData('products'),
      loadDashboardData(true)
    ]);
  };

  const handleDeleteProduct = async (id: number): Promise<void> => {
    await deleteSellerProduct(id);
    await Promise.all([
      loadTabSpecificData('products'),
      loadDashboardData(true)
    ]);
  };

  // Inventory Actions
  const handleAdjustStock = async (productId: number, payload: InventoryAdjustmentPayload): Promise<void> => {
    await adjustInventory(productId, payload);
    await Promise.all([
      loadInventoryPage(inventoryMeta?.page || 1, inventoryTargetSearch || '', inventoryTargetFilter || 'ALL'),
      loadDashboardData(true),
    ]);
  };

  // Order Fulfillment Actions
  const handleUpdateFulfillment = async (orderItemId: number, payload: FulfillmentUpdatePayload): Promise<void> => {
    await updateOrderFulfillment(orderItemId, payload);
    await loadDashboardData(true);
  };

  // Returns Actions
  const handleReviewReturn = async (returnId: number, payload: ReturnReviewPayload): Promise<void> => {
    await reviewReturnRequest(returnId, payload);
    await Promise.all([
      loadTabSpecificData('returns'),
      loadDashboardData(true)
    ]);
  };

  const handleScheduleReturnPickup = async (returnId: number, payload: PickupSchedulePayload): Promise<void> => {
    await scheduleReturnPickup(returnId, payload);
    await loadTabSpecificData('returns');
  };

  const handleUpdateReturnPickup = async (returnId: number, payload: PickupStatusPayload): Promise<void> => {
    await updateReturnPickupStatus(returnId, payload);
    await loadTabSpecificData('returns');
  };

  const handleInspectReturn = async (returnId: number, payload: ReturnInspectionPayload): Promise<void> => {
    await inspectReturn(returnId, payload);
    await Promise.all([loadTabSpecificData('returns'), loadTabSpecificData('refunds')]);
  };

  const handleDispatchReplacement = async (returnId: number, payload: ReplacementDispatchPayload): Promise<void> => {
    await dispatchReplacement(returnId, payload);
    await loadTabSpecificData('returns');
  };

  // Refunds Actions
  const handleReviewRefund = async (refundId: number, payload: RefundReviewPayload): Promise<void> => {
    await reviewRefundRequest(refundId, payload);
    await Promise.all([
      loadTabSpecificData('refunds'),
      loadDashboardData(true)
    ]);
  };

  // Shop Profile Actions
  const handleUpdateProfile = async (payload: UpdateSellerProfilePayload): Promise<boolean> => {
    try {
      await updateSellerProfile(payload);
      const updated = await getSellerProfile();
      setProfile(updated);
      return true;
    } catch (err) {
      console.error('Failed to update shop profile:', err);
      return false;
    }
  };

  const handleReplyInquiry = async (queryId: number, message: string): Promise<void> => {
    await replyToSellerInquiry(queryId, message);
    await loadTabSpecificData('inquiries');
  };

  const handleReplyReview = async (reviewId: number, response: string): Promise<boolean> => {
    try {
      await replyToSellerReview(reviewId, response);
      await loadTabSpecificData('reviews');
      return true;
    } catch (err) {
      console.error('Failed to reply to review:', err);
      return false;
    }
  };

  // Active Tab Title formatting
  const getTabTitle = (tab: SellerActiveTab) => {
    switch (tab) {
      case 'overview': return 'Seller Dashboard Overview';
      case 'analytics': return 'Sales & Performance Analytics';
      case 'products': return 'Product Catalog';
      case 'inventory': return 'Inventory & Stock Control';
      case 'orders': return 'Order Fulfillment';
      case 'returns':
      case 'refunds': return 'Returns & Refunds';
      case 'reviews': return 'Customer Reviews & Feedback';
      case 'inquiries': return 'Product Inquiries & Q&A';
      case 'activity': return 'Merchant Activity & Audit Log';
      case 'profile': return 'Shop Settings & Profile';
      default: return 'Seller Hub';
    }
  };

  // While validating application status for non-approved users
  if (!isApprovedSeller && isCheckingStatus) {
    return (
      <div
        style={{
          minHeight: '100vh',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          backgroundColor: 'var(--bg-primary, #F8F9FA)',
          color: 'var(--text-primary, #1A1D1F)',
        }}
      >
        <div className="seller-spinner" />
        <p style={{ marginTop: '1.25rem', fontSize: '0.92rem', color: 'var(--text-muted, #6C727A)' }}>
          Verifying merchant application status...
        </p>
      </div>
    );
  }

  // Restricted Seller Dashboard Shell for applicants with Draft, Pending, or Rejected status
  if (!isApprovedSeller && (!appStatus || appStatus.status !== 'APPROVED')) {
    const isDraft = !appStatus || !appStatus.status || appStatus.status === 'DRAFT';
    const isPending = appStatus?.status === 'PENDING';
    const isRejected = appStatus?.status === 'REJECTED';

    return (
      <div className="seller-restricted-layout">
        <header className="seller-restricted-header">
          <div className="seller-restricted-header-inner">
            <div className="seller-restricted-brand">
              <span className="seller-restricted-brand-dot" />
              <span>MarketHub</span>
              <span className="seller-restricted-badge">Seller Portal</span>
            </div>

            <div className="seller-restricted-actions">
              <span className="seller-restricted-user-name">
                {currentUser.name}
              </span>
              <ThemeToggle />
              <button
                type="button"
                className="seller-restricted-logout-btn"
                onClick={onLogout}
              >
                Sign Out
              </button>
            </div>
          </div>
        </header>

        <main className="seller-restricted-main">
          <div className="seller-restricted-card">
            {isDraft && (
              <>
                <div className="seller-restricted-card-icon seller-restricted-icon-draft">
                  <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
                    <polyline points="14 2 14 8 20 8" />
                    <line x1="16" y1="13" x2="8" y2="13" />
                    <line x1="16" y1="17" x2="8" y2="17" />
                    <polyline points="10 9 9 9 8 9" />
                  </svg>
                </div>

                <div className="seller-restricted-status-pill pill-draft">
                  Application In Draft
                </div>

                <h1 className="seller-restricted-title">
                  Complete Your Seller Profile
                </h1>

                <p className="seller-restricted-lead">
                  Fill in your full details and submit your seller application. After submission, wait for admin approval. You will be able to access the Seller Dashboard once your application is approved.
                </p>

                {/* Progress Box */}
                <div className="seller-restricted-progress-box">
                  <div className="seller-restricted-progress-header">
                    <span>Progress: Step {appStatus?.current_step || 1} of 4</span>
                    <span>{Math.round(((appStatus?.current_step || 1) / 4) * 100)}% Completed</span>
                  </div>
                  <div className="seller-restricted-progress-bar">
                    <div
                      className="seller-restricted-progress-fill"
                      style={{ width: `${((appStatus?.current_step || 1) / 4) * 100}%` }}
                    />
                  </div>
                  <div className="seller-restricted-steps-list">
                    <span className={appStatus?.current_step && appStatus.current_step >= 1 ? 'is-done' : ''}>1. Basic Details</span>
                    <span className={appStatus?.current_step && appStatus.current_step >= 2 ? 'is-done' : ''}>2. Business Info</span>
                    <span className={appStatus?.current_step && appStatus.current_step >= 3 ? 'is-done' : ''}>3. Address</span>
                    <span className={appStatus?.current_step && appStatus.current_step >= 4 ? 'is-done' : ''}>4. Review & Submit</span>
                  </div>
                </div>

                <div className="seller-restricted-cta-group">
                  <button
                    type="button"
                    className="seller-restricted-btn-primary"
                    onClick={onResumeApplication}
                  >
                    Continue Application →
                  </button>
                </div>
              </>
            )}

            {isPending && (
              <>
                <div className="seller-restricted-card-icon seller-restricted-icon-submitted">
                  <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <rect x="2" y="4" width="20" height="16" rx="2" />
                    <path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7" />
                  </svg>
                </div>

                <div className="seller-restricted-status-pill pill-pending">
                  Application Under Review
                </div>

                <h1 className="seller-restricted-title">
                  Application Submitted
                </h1>

                <p className="seller-restricted-lead">
                  Thank you for applying to sell on MarketHub. Your boutique storefront application has been submitted and is currently being evaluated by our curation team.
                </p>

                <div className="seller-restricted-info-box">
                  <div className="seller-restricted-info-row">
                    <span className="info-label">Shop Name:</span>
                    <span className="info-val">{appStatus?.shop_name || 'Boutique Storefront'}</span>
                  </div>
                  <div className="seller-restricted-info-row">
                    <span className="info-label">Submitted On:</span>
                    <span className="info-val">
                      {appStatus?.created_at
                        ? formatDate(appStatus.created_at)
                        : 'Recently'}
                    </span>
                  </div>
                  <div className="seller-restricted-info-row">
                    <span className="info-label">Current Status:</span>
                    <span className="info-val" style={{ color: 'var(--status-warning-text, #D97706)' }}>Pending Administrative Decision</span>
                  </div>
                </div>
              </>
            )}

            {isRejected && (
              <div className="seller-rejection-card">
                <div className="seller-restricted-card-icon seller-restricted-icon-rejected">
                  <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="10" />
                    <line x1="15" y1="9" x2="9" y2="15" />
                    <line x1="9" y1="9" x2="15" y2="15" />
                  </svg>
                </div>

                <div className="seller-restricted-status-pill pill-rejected">
                  Application Rejected
                </div>

                <h1 className="seller-restricted-title">
                  Application Rejected
                </h1>

                <p className="seller-restricted-lead">
                  Our merchant curation team has reviewed your application and was unable to approve it at this time.
                </p>

                {/* Reason for Rejection Box */}
                <div className="seller-rejection-reason-box">
                  <div className="seller-rejection-reason-title">
                    <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                      <circle cx="12" cy="12" r="10" />
                      <line x1="12" y1="8" x2="12" y2="12" />
                      <line x1="12" y1="16" x2="12.01" y2="16" />
                    </svg>
                    <span>Reason for Rejection</span>
                  </div>
                  <div className="seller-rejection-reason-text">
                    {appStatus?.rejection_reason || 'Incomplete documentation or business verification criteria not met.'}
                  </div>
                </div>

                {/* Details Grid */}
                <div className="seller-restricted-details-grid">
                  <div className="seller-restricted-detail-card">
                    <span className="seller-restricted-detail-label">Reviewed On</span>
                    <span className="seller-restricted-detail-val">
                      {appStatus?.reviewed_at
                        ? formatDate(appStatus.reviewed_at)
                        : 'Recently'}
                    </span>
                  </div>

                  <div className="seller-restricted-detail-card">
                    <span className="seller-restricted-detail-label">Reapply Available In</span>
                    <span className={`seller-restricted-detail-val ${canReapply ? 'is-ready' : 'is-highlight'}`}>
                      {canReapply
                        ? 'Available Now'
                        : daysRemaining === 1
                          ? '1 day'
                          : `${daysRemaining} days`}
                    </span>
                  </div>

                  <div className="seller-restricted-detail-card">
                    <span className="seller-restricted-detail-label">You Can Reapply On</span>
                    <span className="seller-restricted-detail-val">
                      {eligibleDate
                        ? formatDate(eligibleDate)
                        : '30 days from review'}
                    </span>
                  </div>
                </div>

                {/* Cooldown Explanatory Banner */}
                {canReapply ? (
                  <div className="seller-cooldown-notice is-eligible">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                      <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14" />
                      <polyline points="22 4 12 14.01 9 11.01" />
                    </svg>
                    <span>You can reapply now! Please update your shop details and submit a new application.</span>
                  </div>
                ) : (
                  <div className="seller-cooldown-notice is-waiting">
                    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                      <circle cx="12" cy="12" r="10" />
                      <polyline points="12 6 12 12 16 14" />
                    </svg>
                    <span>
                      {daysRemaining === 1
                        ? 'Reapplication cooldown is active. You can reapply tomorrow.'
                        : `Reapplication cooldown is active. Reapplication available in ${daysRemaining} days.`}
                    </span>
                  </div>
                )}

                {/* CTA Action */}
                <div className="seller-restricted-cta-group">
                  {canReapply ? (
                    <button
                      type="button"
                      className="seller-restricted-btn-primary"
                      onClick={handleReapplyClick}
                    >
                      Reapply Now →
                    </button>
                  ) : (
                    <button
                      type="button"
                      className="seller-restricted-btn-primary is-disabled"
                      disabled
                      title="Reapplication will be unlocked when the 30-day cooldown expires."
                    >
                      Reapply Now ({daysRemaining === 1 ? 'Available in 1 day' : `Available in ${daysRemaining} days`})
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        </main>
      </div>
    );
  }

  if (applicationStatusOnly) return null;

  return (
    <div className="seller-layout seller-dashboard-layout">
      {/* Mobile Drawer Overlay */}
      {isMobileSidebarOpen && (
        <div
          className="seller-mobile-overlay"
          onClick={() => setIsMobileSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Sidebar Navigation */}
      <SellerSidebar
        activeTab={activeTab}
        onTabChange={handleSelectTab}
        currentUser={currentUser}
        shopName={profile?.shop_name}
        lowStockCount={overviewStats?.low_stock_products || 0}
        pendingOrdersCount={
          (overviewStats?.new_orders || 0) + (overviewStats?.processing_orders || 0)
        }
        pendingReturnsCount={overviewStats?.pending_returns || 0}
        pendingRefundsCount={overviewStats?.pending_refunds ?? 0}
        onLogout={onLogout}
        isOpenMobile={isMobileSidebarOpen}
        onCloseMobile={() => setIsMobileSidebarOpen(false)}
      />

      {/* Main Workspace Area */}
      <main className="seller-main seller-dashboard-main">
        {/* Top Header Bar (Stitch Console Brand) */}
        <header className="seller-header seller-top-bar">
          <div className="seller-header-left seller-top-bar-left">
            <button
              type="button"
              className="seller-mobile-toggle seller-mobile-menu-btn"
              onClick={() => setIsMobileSidebarOpen(true)}
              aria-label="Open seller navigation menu"
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="3" y1="12" x2="21" y2="12" />
                <line x1="3" y1="6" x2="21" y2="6" />
                <line x1="3" y1="18" x2="21" y2="18" />
              </svg>
            </button>
            <h1 className="seller-page-title">{getTabTitle(activeTab)}</h1>
          </div>

          <div className="seller-header-right seller-top-bar-right">
            <SellerNotificationCenter onNavigateTab={handleSelectTab} />
            <ThemeToggle className="theme-toggle-dashboard" />
            <button
              type="button"
              className="seller-header-logout-btn"
              onClick={onLogout}
              title="Sign out of seller portal"
              aria-label="Sign out"
            >
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4" />
                <polyline points="16 17 21 12 16 7" />
                <line x1="21" y1="12" x2="9" y2="12" />
              </svg>
              <span>Logout</span>
            </button>
          </div>
        </header>

        {/* Global Error Banner */}
        {error && (
          <div className="seller-error-banner">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.5rem' }}>
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                <circle cx="12" cy="12" r="10" />
                <line x1="12" y1="8" x2="12" y2="12" />
                <line x1="12" y1="16" x2="12.01" y2="16" />
              </svg>
              <span>{error}</span>
            </span>
            <button
              onClick={() => loadDashboardData()}
              className="seller-btn seller-btn-secondary"
              style={{ padding: '0.3rem 0.75rem', fontSize: '0.8rem' }}
            >
              Retry
            </button>
          </div>
        )}

        {/* Tab Content Container */}
        <div className="seller-content">
          {isLoading && !overviewStats && activeTab === 'overview' ? (
            <div className="seller-loading-state" style={{ minHeight: '60vh' }}>
              <div className="seller-spinner" />
              <p>Loading seller dashboard...</p>
            </div>
          ) : (
            <>
              {activeTab === 'overview' && (
                <SellerOverviewTab
                  stats={overviewStats}
                  isLoading={isLoading}
                  error={error}
                  onNavigateTab={handleSelectTab}
                  onOpenAddProductModal={() => {
                    setActiveTab('products');
                    setIsAddModalOpen(true);
                  }}
                  currentUser={currentUser}
                />
              )}

              {activeTab === 'analytics' && (
                <SellerAnalyticsTab
                  onNavigateTab={handleSelectTab}
                  initialSubTab={analyticsTargetSubTab || undefined}
                />
              )}

              {activeTab === 'products' && (
                <SellerProductsTab
                  products={products}
                  totalProducts={totalProducts}
                  categories={categories}
                  isLoading={isLoading}
                  error={error}
                  targetStatus={productsTargetStatus}
                  targetSearch={productsTargetSearch}
                  onCreateProduct={handleCreateProduct}
                  onUpdateProduct={handleUpdateProduct}
                  onDeleteProduct={handleDeleteProduct}
                  onRefreshProducts={() => loadDashboardData(true)}
                  onProductsQuery={loadProductsPage}
                  isAddModalOpen={isAddModalOpen}
                  setIsAddModalOpen={setIsAddModalOpen}
                />
              )}

              {activeTab === 'offers' && (
                <SellerOffersTab />
              )}

              {activeTab === 'inventory' && (
                <SellerInventoryTab
                  inventory={inventory}
                  inventoryMeta={inventoryMeta}
                  isLoading={isLoading}
                  error={error}
                  targetFilter={inventoryTargetFilter}
                  targetSearch={inventoryTargetSearch}
                  onAdjustStock={handleAdjustStock}
                  onInventoryQuery={loadInventoryPage}
                />
              )}

              {activeTab === 'orders' && (
                <SellerOrdersTab
                  orders={orders}
                  totalOrders={totalOrders}
                  isLoading={isLoading}
                  error={error}
                  targetStatus={ordersTargetStatus}
                  targetPaymentStatus={ordersTargetPaymentStatus}
                  targetSearch={ordersTargetSearch}
                  targetStartDate={ordersTargetStartDate}
                  targetEndDate={ordersTargetEndDate}
                  targetNavTimestamp={ordersNavTimestamp}
                  onUpdateFulfillment={handleUpdateFulfillment}
                  onOrdersQuery={loadOrdersPage}
                />
              )}

              {(activeTab === 'returns' || activeTab === 'refunds') && (
                <div className="seller-unified-returns-container">
                  <div
                    className="seller-subtab-nav"
                    style={{
                      display: 'flex',
                      gap: '0.5rem',
                      marginBottom: '1.25rem',
                      borderBottom: '1px solid var(--border-subtle, rgba(0,0,0,0.08))',
                      paddingBottom: '0.75rem',
                    }}
                  >
                    <button
                      type="button"
                      className={`seller-filter-tab ${returnsSubTab === 'returns' ? 'is-active' : ''}`}
                      onClick={() => setReturnsSubTab('returns')}
                      style={{ fontSize: '0.85rem', padding: '0.5rem 1rem' }}
                    >
                      Return Requests &amp; Exchanges ({totalReturns})
                    </button>
                    <button
                      type="button"
                      className={`seller-filter-tab ${returnsSubTab === 'refunds' ? 'is-active' : ''}`}
                      onClick={() => {
                        setReturnsSubTab('refunds');
                      }}
                      style={{ fontSize: '0.85rem', padding: '0.5rem 1rem' }}
                    >
                      Refund Claims &amp; Recommendations ({totalRefunds || refunds.length})
                    </button>
                  </div>

                  {returnsSubTab === 'returns' ? (
                    <SellerReturnsTab
                      returns={returns}
                      totalReturns={totalReturns}
                      isLoading={isLoading}
                      error={error}
                      targetFilter={returnsTargetStatus}
                      onReviewReturn={handleReviewReturn}
                      onSchedulePickup={handleScheduleReturnPickup}
                      onUpdatePickup={handleUpdateReturnPickup}
                      onInspectReturn={handleInspectReturn}
                      onDispatchReplacement={handleDispatchReplacement}
                      onReturnsQuery={loadReturnsPage}
                    />
                  ) : (
                    <SellerRefundsTab
                      refunds={refunds}
                      totalRefunds={totalRefunds}
                      isLoading={isLoading}
                      error={error}
                      targetStatus={refundsTargetStatus}
                      onReviewRefund={handleReviewRefund}
                      onRefundsQuery={loadRefundsPage}
                    />
                  )}
                </div>
              )}

              {activeTab === 'reviews' && (
                <SellerReviewsTab
                  reviews={reviews}
                  totalReviews={totalReviews}
                  summary={reviewsSummary || undefined}
                  shopName={profile?.shop_name || overviewStats?.shop_name}
                  isLoading={isLoading}
                  onReplyReview={handleReplyReview}
                  onReviewsQuery={loadReviewsPage}
                />
              )}

              {activeTab === 'inquiries' && (
                <SellerInquiriesTab
                  inquiries={inquiries}
                  totalInquiries={totalInquiries}
                  isLoading={isLoading}
                  targetFilter={inquiriesTargetFilter}
                  targetSearch={inquiriesTargetSearch}
                  onReply={handleReplyInquiry}
                  onInquiriesQuery={loadInquiriesPage}
                />
              )}

              {activeTab === 'activity' && (
                <SellerActivityHistoryTab />
              )}

              {activeTab === 'profile' && (
                <SellerProfileTab
                  profile={profile}
                  onUpdateProfile={handleUpdateProfile}
                  isLoading={isLoading}
                />
              )}
            </>
          )}
        </div>
      </main>
    </div>
  );
};

export { SellerDashboard as SellerDashboardPage };
export default SellerDashboard;
