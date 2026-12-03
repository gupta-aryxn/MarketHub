import { useState, useEffect, useCallback } from 'react'
import type { AuthUser } from '../../../shared/types/auth'
import type {
  AdminActiveTab,
  AdminDashboardStatsResponse,
  AdminUsersListResponse,
  AdminApplicationsListResponse,
} from '../types'
import * as adminService from '../services/adminService'
import { AdminSidebar } from '../layouts/AdminSidebar'
import { AdminOverviewTab } from './dashboard/AdminOverviewTab'
import { AdminUsersTab } from './users/AdminUsersTab'
import { AdminApplicationsTab } from './sellers/AdminApplicationsTab'
import { AdminOrdersTab } from './orders/AdminOrdersTab'
import { AdminReturnsTab } from './returns/AdminReturnsTab'
import { AdminQueriesTab } from './support/AdminQueriesTab'
import { AdminSellerProductsTab } from './products/AdminSellerProductsTab'
import { AdminOffersTab } from './AdminOffersTab'
import { AdminCategoriesTab } from './categories/AdminCategoriesTab'
import { AdminAuditLogsTab } from './settings/AdminAuditLogsTab'
import { AdminSettingsTab } from './settings/AdminSettingsTab'
import { AdminNotificationMonitoring } from './notifications/AdminNotificationMonitoring'
import { AdminNotification } from './notifications/AdminNotification'
import { AdminReviewsTab } from './AdminReviewsTab'
import { AdminSalesAnalyticsTab } from './analytics/AdminSalesAnalyticsTab'
import { AdminSellerAnalyticsTab } from './analytics/AdminSellerAnalyticsTab'
import { AdminProductAnalyticsTab } from './analytics/AdminProductAnalyticsTab'
import { ThemeToggle } from '../../../shared/components/ThemeToggle'
import '../../../styles/components/AdminDashboard.css'

interface AdminDashboardProps {
  currentUser: AuthUser | null
  onLogout: () => void
}

function getTabTitle(tab: AdminActiveTab): string {
  switch (tab) {
    case 'overview':
      return 'Dashboard Overview'
    case 'users':
      return 'Users Management'
    case 'sellers':
      return 'Seller Management'
    case 'applications':
      return 'Seller Applications'
    case 'orders':
      return 'Marketplace Orders'
    case 'returns':
      return 'Returns & Refunds'
    case 'queries':
      return 'Customer Queries'
    case 'products':
      return 'Seller Products'
    case 'offers':
      return 'Promotional Offers Review'
    case 'categories':
      return 'Category Management'
    case 'reviews':
      return 'Reviews & Ratings'
    case 'refunds':
      return 'Refund Management'
    case 'analytics':
    case 'analytics-sales':
    case 'analytics-sellers':
    case 'analytics-products':
      return 'Marketplace Analytics'
    case 'notifications':
      return 'Notification Management'
    case 'audit-logs':
      return 'Administrative Audit Logs'
    case 'settings':
      return 'Platform Settings'
    default:
      return 'Admin Portal'
  }
}

/**
 * Main Admin Dashboard Orchestrator Component.
 *
 * Responsibilities:
 * 1. Manages active view tab state ('overview', 'users', 'applications', etc.).
 * 2. Fetches database statistics, users directory, and merchant applications.
 * 3. Handles seller application review workflows (approve/reject).
 * 4. Renders responsive layout (sidebar + topbar + active tab component).
 */
export function AdminDashboard({ currentUser, onLogout }: AdminDashboardProps) {
  const [statsDateRange, setStatsDateRange] = useState(() => {
    const today = new Date()
    const start = new Date(today)
    start.setDate(start.getDate() - 29)
    const formatYMD = (d: Date) => {
      const y = d.getFullYear()
      const m = String(d.getMonth() + 1).padStart(2, '0')
      const day = String(d.getDate()).padStart(2, '0')
      return `${y}-${m}-${day}`
    }
    return { start: formatYMD(start), end: formatYMD(today) }
  })

  // Navigation & Drawer State
  const [activeTab, setActiveTab] = useState<AdminActiveTab>('overview')
  const [isMobileSidebarOpen, setIsMobileSidebarOpen] = useState(false)
  const [userSelectedAnalyticsSubTab, setUserSelectedAnalyticsSubTab] = useState<'sales' | 'sellers' | 'products'>('sales')

  const effectiveAnalyticsSubTab: 'sales' | 'sellers' | 'products' =
    activeTab === 'analytics-sellers'
      ? 'sellers'
      : activeTab === 'analytics-products'
        ? 'products'
        : activeTab === 'analytics-sales'
          ? 'sales'
          : userSelectedAnalyticsSubTab

  // 1. Overview Tab Data State
  const [stats, setStats] = useState<AdminDashboardStatsResponse | null>(null)
  const [isLoadingStats, setIsLoadingStats] = useState(true)
  const [statsError, setStatsError] = useState<string | null>(null)

  // 2. Users Tab Data & Filter State
  const userPageSize = 10
  const [usersData, setUsersData] = useState<AdminUsersListResponse | null>(null)
  const [isLoadingUsers, setIsLoadingUsers] = useState(false)
  const [usersError, setUsersError] = useState<string | null>(null)
  const [userRoleFilter, setUserRoleFilter] = useState('ALL')
  const [userApprovalFilter, setUserApprovalFilter] = useState('ALL')
  const [userSortBy, setUserSortBy] = useState('registered_desc')
  const [userSearchTerm, setUserSearchTerm] = useState('')
  const [debouncedSearchTerm, setDebouncedSearchTerm] = useState('')
  const [userStartDate, setUserStartDate] = useState('')
  const [userEndDate, setUserEndDate] = useState('')
  const [userPage, setUserPage] = useState(1)
  const [selectedSellerId, setSelectedSellerId] = useState<number | null>(null)
  const [selectedAnalyticsProductId, setSelectedAnalyticsProductId] = useState<number | null>(null)
  const [selectedAnalyticsSellerId, setSelectedAnalyticsSellerId] = useState<number | null>(null)

  // 3. Seller Applications Tab Data State
  const [applicationsData, setApplicationsData] =
    useState<AdminApplicationsListResponse | null>(null)
  const [isLoadingApplications, setIsLoadingApplications] = useState(false)
  const [applicationsError, setApplicationsError] = useState<string | null>(null)
  const [appStatusFilter, setAppStatusFilter] = useState('ALL')
  const [appSearchTerm, setAppSearchTerm] = useState('')
  const [debouncedAppSearchTerm, setDebouncedAppSearchTerm] = useState('')
  const [appStartDate, setAppStartDate] = useState('')
  const [appEndDate, setAppEndDate] = useState('')
  const [appPage, setAppPage] = useState(1)
  const APPLICATION_PAGE_SIZE = 10
  const [actionInProgressId, setActionInProgressId] = useState<number | null>(null)
  const [actionNotice, setActionNotice] = useState<string | null>(null)

  // 4. Initial filter context for drill-down navigation
  const [orderInitialFilters, setOrderInitialFilters] = useState<{
    startDate?: string
    endDate?: string
    status?: string
    paymentStatus?: string
  } | null>(null)

  const [returnsInitialFilters, setReturnsInitialFilters] = useState<{
    view?: 'returns' | 'refunds'
    status?: string
    startDate?: string
    endDate?: string
  } | null>(null)

  const [productInitialStatusFilter, setProductInitialStatusFilter] = useState<'ALL' | 'ACTIVE' | 'INACTIVE'>('ALL')
  const [queriesInitialStatus, setQueriesInitialStatus] = useState<string>('ALL')

  const handleNavigateToUsers = useCallback((filters?: { role?: string; approvalStatus?: string; startDate?: string; endDate?: string }) => {
    setUserRoleFilter(filters?.role || 'ALL')
    setUserApprovalFilter(filters?.approvalStatus || 'ALL')
    setUserSearchTerm('')
    setUserStartDate(filters?.startDate || '')
    setUserEndDate(filters?.endDate || '')
    setUserPage(1)
    setIsLoadingUsers(true)
    setActiveTab('users')
  }, [])

  const handleNavigateToApplications = useCallback((target?: string | { status?: string; startDate?: string; endDate?: string }) => {
    if (typeof target === 'string') {
      setAppStatusFilter(target || 'ALL')
    } else if (target && typeof target === 'object') {
      if (target.status) setAppStatusFilter(target.status)
      if (target.startDate !== undefined) setAppStartDate(target.startDate)
      if (target.endDate !== undefined) setAppEndDate(target.endDate)
    } else {
      setAppStatusFilter('ALL')
    }
    setAppSearchTerm('')
    setAppPage(1)
    setIsLoadingApplications(true)
    setActiveTab('applications')
  }, [])

  const handleNavigateToProducts = useCallback((filters?: { status?: 'active' | 'inactive' | 'ALL' }) => {
    const st = filters?.status?.toUpperCase()
    setProductInitialStatusFilter(st === 'ACTIVE' ? 'ACTIVE' : st === 'INACTIVE' ? 'INACTIVE' : 'ALL')
    setSelectedSellerId(null)
    setActiveTab('products')
  }, [])

  const handleNavigateToOrders = useCallback((filters?: {
    startDate?: string
    endDate?: string
    status?: string
    paymentStatus?: string
  }) => {
    setOrderInitialFilters(filters || null)
    setActiveTab('orders')
  }, [])

  const handleNavigateToReturns = useCallback((filters?: {
    view?: 'returns' | 'refunds'
    status?: string
    startDate?: string
    endDate?: string
  }) => {
    const v = filters?.view || 'returns'
    setReturnsInitialFilters(filters || null)
    setActiveTab(v === 'refunds' ? 'refunds' : 'returns')
  }, [])

  const handleNavigateToRefunds = useCallback((filters?: {
    status?: string
    startDate?: string
    endDate?: string
  }) => {
    setReturnsInitialFilters({
      view: 'refunds',
      status: filters?.status,
      startDate: filters?.startDate,
      endDate: filters?.endDate,
    })
    setActiveTab('refunds')
  }, [])

  const handleNavigateToQueries = useCallback((statusFilter?: string) => {
    setQueriesInitialStatus(statusFilter || 'ALL')
    setActiveTab('queries')
  }, [])

  const handleNavigateToProductAnalytics = useCallback((productId?: number) => {
    setSelectedAnalyticsProductId(productId ?? null)
    setUserSelectedAnalyticsSubTab('products')
    setActiveTab('analytics-products')
  }, [])

  const handleNavigateToSellerAnalytics = useCallback((sellerId?: number) => {
    setSelectedAnalyticsSellerId(sellerId ?? null)
    setUserSelectedAnalyticsSubTab('sellers')
    setActiveTab('analytics-sellers')
  }, [])

  // ---------------------------------------------------------------------------
  // Search Input Debouncing (delays search requests by 300ms to prevent lag)
  // ---------------------------------------------------------------------------
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearchTerm(userSearchTerm)
      setUserPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [userSearchTerm])

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedAppSearchTerm(appSearchTerm)
      setAppPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [appSearchTerm])

  // ---------------------------------------------------------------------------
  // API Fetch Functions (communicates with backend via adminService)
  // ---------------------------------------------------------------------------

  // Fetch KPI metrics, registration trends, and activity
  const fetchStats = useCallback(async () => {
    try {
      const data = await adminService.getAdminStats(statsDateRange.start, statsDateRange.end)
      setStatsError(null)
      setStats(data)
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : 'Could not fetch admin dashboard statistics.'
      setStatsError(msg)
    } finally {
      setIsLoadingStats(false)
    }
  }, [statsDateRange])

  // Fetch paginated user accounts with optional role filter, search, and date range
  const fetchUsers = useCallback(
    async (
      role = userRoleFilter,
      search = debouncedSearchTerm,
      page = userPage,
      applicationStatus = userApprovalFilter,
      sortBy = userSortBy,
      startDate = userStartDate,
      endDate = userEndDate
    ) => {
      setIsLoadingUsers(true)
      setUsersError(null)
      const offset = (page - 1) * userPageSize
      try {
        const data = await adminService.getAdminUsers(
          role,
          search,
          userPageSize,
          offset,
          role === 'SELLER' ? applicationStatus : 'ALL',
          sortBy,
          startDate || undefined,
          endDate || undefined
        )
        setUsersData(data)
      } catch (err) {
        const msg =
          err instanceof Error ? err.message : 'Could not fetch platform users from database.'
        setUsersError(msg)
      } finally {
        setIsLoadingUsers(false)
      }
    },
    [userRoleFilter, debouncedSearchTerm, userPage, userApprovalFilter, userSortBy, userPageSize, userStartDate, userEndDate]
  )

  // Fetch seller applications filtered by review status, search, and date range
  const fetchApplications = useCallback(
    async (
      status = appStatusFilter,
      page = appPage,
      search = debouncedAppSearchTerm,
      startDate = appStartDate,
      endDate = appEndDate
    ) => {
      setIsLoadingApplications(true)
      setApplicationsError(null)
      try {
        const data = await adminService.getAdminApplications(
          status,
          APPLICATION_PAGE_SIZE,
          (page - 1) * APPLICATION_PAGE_SIZE,
          search,
          startDate || undefined,
          endDate || undefined
        )
        setApplicationsData(data)
      } catch (err) {
        setApplicationsError(err instanceof Error ? err.message : 'Could not load seller applications.')
      } finally {
        setIsLoadingApplications(false)
      }
    },
    [appStatusFilter, appPage, debouncedAppSearchTerm, appStartDate, appEndDate]
  )

  // ---------------------------------------------------------------------------
  // Lifecycle Effects: Fetch data when the user switches tabs or changes filters
  // ---------------------------------------------------------------------------

  // Load overview metrics on entry and whenever the selected date range changes.
  useEffect(() => {
    let isMounted = true
    adminService
      .getAdminStats(statsDateRange.start, statsDateRange.end)
      .then((data) => {
        if (isMounted) {
          setStats(data)
          setStatsError(null)
          setIsLoadingStats(false)
        }
      })
      .catch((err) => {
        if (isMounted) {
          setStatsError(
            err instanceof Error ? err.message : 'Could not fetch admin dashboard statistics.'
          )
          setIsLoadingStats(false)
        }
      })
    return () => {
      isMounted = false
    }
  }, [statsDateRange])

  // Fetch users when entering the Users/Sellers tab or when filters/page/dates change
  useEffect(() => {
    if (activeTab !== 'users' && activeTab !== 'sellers') return
    let isMounted = true
    const offset = (userPage - 1) * userPageSize

    adminService
      .getAdminUsers(
        userRoleFilter,
        debouncedSearchTerm,
        userPageSize,
        offset,
        userRoleFilter === 'SELLER' ? userApprovalFilter : 'ALL',
        userSortBy,
        userStartDate || undefined,
        userEndDate || undefined
      )
      .then((data) => {
        if (isMounted) {
          setUsersData(data)
          setIsLoadingUsers(false)
          setUsersError(null)
        }
      })
      .catch((err) => {
        if (isMounted) {
          setIsLoadingUsers(false)
          setUsersError(
            err instanceof Error ? err.message : 'Could not fetch platform users from database.'
          )
        }
      })
    return () => {
      isMounted = false
    }
  }, [activeTab, userRoleFilter, userApprovalFilter, userSortBy, debouncedSearchTerm, userPage, userPageSize, userStartDate, userEndDate])

  // Fetch seller applications when entering the Applications tab or changing status filter / search / date range
  useEffect(() => {
    if (activeTab !== 'applications') return
    let isMounted = true
    adminService
      .getAdminApplications(
        appStatusFilter,
        APPLICATION_PAGE_SIZE,
        (appPage - 1) * APPLICATION_PAGE_SIZE,
        debouncedAppSearchTerm,
        appStartDate || undefined,
        appEndDate || undefined
      )
      .then((data) => {
        if (isMounted) {
          setApplicationsData(data)
          setApplicationsError(null)
          setIsLoadingApplications(false)
        }
      })
      .catch((err) => {
        if (isMounted) {
          setApplicationsError(
            err instanceof Error ? err.message : 'Could not load seller applications.'
          )
          setIsLoadingApplications(false)
        }
      })
    return () => {
      isMounted = false
    }
  }, [activeTab, appStatusFilter, appPage, debouncedAppSearchTerm, appStartDate, appEndDate])

  // Handle application review (approve or reject)
  const handleReviewApplication = async (
    applicationId: number,
    decision: 'APPROVED' | 'REJECTED',
    rejectionReason?: string
  ) => {
    if (actionInProgressId !== null) return
    setActionInProgressId(applicationId)
    setActionNotice(null)

    try {
      const res = await adminService.reviewApplication(applicationId, decision, rejectionReason)
      setActionNotice(
        res.message ||
        `Application for "${res.application.shop_name}" was ${decision.toLowerCase()} successfully.`
      )
      // Refresh applications and dashboard metrics concurrently
      await Promise.all([
        fetchApplications(appStatusFilter, 1),
        fetchStats(),
        ...(activeTab === 'users'
          ? [fetchUsers(userRoleFilter, debouncedSearchTerm, 1, userApprovalFilter, userSortBy)]
          : []),
      ])
      if (activeTab === 'users') setUserPage(1)
      if (activeTab === 'applications') setAppPage(1)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to update application.'
      setActionNotice(`Error: ${msg}`)
      throw err
    } finally {
      setActionInProgressId(null)
    }
  }

  // Handle retrying/triggering applicant notification for an approved/rejected application
  const handleRetryNotification = async (applicationId: number) => {
    if (actionInProgressId !== null) return
    setActionInProgressId(applicationId)
    setActionNotice(null)

    try {
      const res = await adminService.retryApplicationNotification(applicationId)
      setActionNotice(res.message || 'Applicant notification dispatched successfully.')
      await fetchApplications(appStatusFilter)
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to dispatch applicant notification.'
      setActionNotice(`Notification error: ${msg}`)
    } finally {
      setActionInProgressId(null)
    }
  }

  // ---------------------------------------------------------------------------
  // Render Layout
  // ---------------------------------------------------------------------------
  return (
    <div className="admin-layout admin-dashboard-layout">
      {/* Mobile Drawer Overlay */}
      {isMobileSidebarOpen && (
        <div
          className="admin-mobile-overlay"
          onClick={() => setIsMobileSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* 1. Sidebar Navigation */}
      <AdminSidebar
        activeTab={activeTab}
        setActiveTab={(tab) => {
          if (tab === 'orders') setOrderInitialFilters(null)
          if (tab === 'returns' || tab === 'refunds') setReturnsInitialFilters(null)
          if (tab === 'products') setProductInitialStatusFilter('ALL')
          if (tab === 'queries') setQueriesInitialStatus('ALL')
          if (tab === 'users') {
            setUserRoleFilter('ALL')
            setUserApprovalFilter('ALL')
          }
          setActiveTab(tab)
          if (tab === 'applications') setIsLoadingApplications(true)
        }}
        isMobileOpen={isMobileSidebarOpen}
        setIsMobileOpen={setIsMobileSidebarOpen}
        currentUser={currentUser}
        onLogout={onLogout}
      />

      {/* 2. Main Content & Header */}
      <main className="admin-main admin-dashboard-main">
        {/* Top Header Bar */}
        <header className="admin-header admin-top-bar admin-topbar">
          <div className="admin-header-left admin-top-bar-left admin-topbar-left">
            <button
              type="button"
              className="admin-mobile-toggle admin-mobile-menu-btn"
              onClick={() => setIsMobileSidebarOpen(true)}
              aria-label="Open admin navigation menu"
            >
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                <line x1="3" y1="12" x2="21" y2="12" />
                <line x1="3" y1="6" x2="21" y2="6" />
                <line x1="3" y1="18" x2="21" y2="18" />
              </svg>
            </button>
            <h1 className="admin-page-title">{getTabTitle(activeTab)}</h1>
          </div>

          <div className="admin-header-right admin-top-bar-right admin-topbar-right">
            <ThemeToggle className="theme-toggle-dashboard" />
            <button
              type="button"
              className="admin-header-logout-btn"
              onClick={onLogout}
              title="Sign out of administrator session"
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

        {/* Content Body */}
        <div className="admin-content">
          {/* Action Notice Toast with 3s auto-dismiss & manual close */}
          <AdminNotification
            message={actionNotice}
            onClose={() => setActionNotice(null)}
          />

          {/* TAB 1: OVERVIEW */}
          {activeTab === 'overview' && (
            <AdminOverviewTab
              stats={stats}
              isLoading={isLoadingStats}
              error={statsError}
              dateRangeStart={statsDateRange.start}
              dateRangeEnd={statsDateRange.end}
              onDateRangeChange={(start, end) => {
                setIsLoadingStats(true)
                setStatsDateRange({ start, end })
              }}
              onNavigateToUsers={handleNavigateToUsers}
              onNavigateToApplications={handleNavigateToApplications}
              onNavigateToProducts={handleNavigateToProducts}
              onNavigateToProductAnalytics={handleNavigateToProductAnalytics}
              onNavigateToSellerAnalytics={handleNavigateToSellerAnalytics}
              onNavigateToOrders={handleNavigateToOrders}
              onNavigateToSalesAnalytics={() => {
                setUserSelectedAnalyticsSubTab('sales')
                setActiveTab('analytics-sales')
              }}
              onNavigateToReturns={handleNavigateToReturns}
              onNavigateToRefunds={handleNavigateToRefunds}
              onNavigateToQueries={handleNavigateToQueries}
              onNavigateToCategories={() => {
                setActiveTab('categories')
              }}
              onReviewApplication={handleReviewApplication}
              actionInProgressId={actionInProgressId}
              onRetry={() => {
                setIsLoadingStats(true)
                void fetchStats()
              }}
              onLogout={onLogout}
            />
          )}

          {/* TAB 2: USERS MANAGEMENT (All Users) */}
          {activeTab === 'users' && (
            <AdminUsersTab
              usersData={usersData}
              isLoading={isLoadingUsers}
              error={usersError}
              roleFilter={userRoleFilter}
              onRoleFilterChange={(role) => {
                setUserRoleFilter(role)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              approvalFilter={userApprovalFilter}
              onApprovalFilterChange={(status) => {
                setUserApprovalFilter(status)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              sortBy={userSortBy}
              onSortByChange={(sort) => {
                setUserSortBy(sort)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              stats={stats?.overview ?? null}
              searchTerm={userSearchTerm}
              onSearchTermChange={(term) => {
                setUserSearchTerm(term)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              currentPage={userPage}
              pageSize={userPageSize}
              startDate={userStartDate}
              endDate={userEndDate}
              onDateRangeChange={(start, end) => {
                setUserStartDate(start)
                setUserEndDate(end)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              onPageChange={(page) => {
                setUserPage(page)
                setIsLoadingUsers(true)
              }}
              onReview={handleReviewApplication}
              actionInProgressId={actionInProgressId}
              onViewSellerProducts={(sellerId) => {
                setSelectedSellerId(sellerId)
                setActiveTab('products')
              }}
              onRetry={() =>
                fetchUsers(
                  userRoleFilter,
                  debouncedSearchTerm,
                  userPage,
                  userApprovalFilter,
                  userSortBy,
                  userStartDate,
                  userEndDate
                )
              }
              onSellerStatusChanged={() => {
                void fetchStats()
                void fetchUsers(userRoleFilter, debouncedSearchTerm, userPage, userApprovalFilter, userSortBy, userStartDate, userEndDate)
              }}
            />
          )}

          {/* TAB: SELLER MANAGEMENT (Filtered by SELLER) */}
          {activeTab === 'sellers' && (
            <AdminUsersTab
              usersData={usersData}
              isLoading={isLoadingUsers}
              error={usersError}
              roleFilter="SELLER"
              onRoleFilterChange={(role) => {
                setUserRoleFilter(role)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              approvalFilter={userApprovalFilter}
              onApprovalFilterChange={(status) => {
                setUserApprovalFilter(status)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              sortBy={userSortBy}
              onSortByChange={(sort) => {
                setUserSortBy(sort)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              stats={stats?.overview ?? null}
              searchTerm={userSearchTerm}
              onSearchTermChange={(term) => {
                setUserSearchTerm(term)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              currentPage={userPage}
              pageSize={userPageSize}
              startDate={userStartDate}
              endDate={userEndDate}
              onDateRangeChange={(start, end) => {
                setUserStartDate(start)
                setUserEndDate(end)
                setUserPage(1)
                setIsLoadingUsers(true)
              }}
              onPageChange={(page) => {
                setUserPage(page)
                setIsLoadingUsers(true)
              }}
              onReview={handleReviewApplication}
              actionInProgressId={actionInProgressId}
              onViewSellerProducts={(sellerId) => {
                setSelectedSellerId(sellerId)
                setActiveTab('products')
              }}
              onRetry={() =>
                fetchUsers(
                  'SELLER',
                  debouncedSearchTerm,
                  userPage,
                  userApprovalFilter,
                  userSortBy,
                  userStartDate,
                  userEndDate
                )
              }
              onSellerStatusChanged={() => {
                void fetchStats()
                void fetchUsers('SELLER', debouncedSearchTerm, userPage, userApprovalFilter, userSortBy, userStartDate, userEndDate)
              }}
            />
          )}

          {/* TAB 3: SELLER APPLICATIONS */}
          {activeTab === 'applications' && (
            <AdminApplicationsTab
              applicationsData={applicationsData}
              isLoading={isLoadingApplications}
              error={applicationsError}
              statusFilter={appStatusFilter}
              onStatusFilterChange={(status) => {
                setAppStatusFilter(status)
                setAppPage(1)
                setIsLoadingApplications(true)
              }}
              searchTerm={appSearchTerm}
              onSearchTermChange={(term) => {
                setAppSearchTerm(term)
                setAppPage(1)
                setIsLoadingApplications(true)
              }}
              currentPage={appPage}
              pageSize={APPLICATION_PAGE_SIZE}
              totalCount={applicationsData?.total ?? 0}
              startDate={appStartDate}
              endDate={appEndDate}
              onDateRangeChange={(start, end) => {
                setAppStartDate(start)
                setAppEndDate(end)
                setAppPage(1)
                setIsLoadingApplications(true)
              }}
              onPageChange={(page) => {
                setAppPage(page)
                setIsLoadingApplications(true)
              }}
              onRetry={() => void fetchApplications(appStatusFilter, appPage, debouncedAppSearchTerm, appStartDate, appEndDate)}
              onReview={handleReviewApplication}
              onRetryNotification={handleRetryNotification}
              actionInProgressId={actionInProgressId}
            />
          )}

          {/* TAB 4: ORDERS */}
          {activeTab === 'orders' && (
            <AdminOrdersTab
              key={JSON.stringify(orderInitialFilters || {})}
              initialStartDate={orderInitialFilters?.startDate}
              initialEndDate={orderInitialFilters?.endDate}
              initialStatus={orderInitialFilters?.status}
              initialPaymentStatus={orderInitialFilters?.paymentStatus}
            />
          )}
          {(activeTab === 'returns' || activeTab === 'refunds') && (
            <AdminReturnsTab
              key={`${activeTab}-${JSON.stringify(returnsInitialFilters || {})}`}
              initialView={returnsInitialFilters?.view || (activeTab === 'refunds' ? 'refunds' : 'returns')}
              initialStatus={returnsInitialFilters?.status || 'ALL'}
              initialStartDate={returnsInitialFilters?.startDate || ''}
              initialEndDate={returnsInitialFilters?.endDate || ''}
            />
          )}

          {/* TAB 5: SELLER PRODUCTS */}
          {activeTab === 'products' && (
            <AdminSellerProductsTab
              key={`products-${productInitialStatusFilter}-${selectedSellerId}`}
              onRefreshStats={fetchStats}
              sellerId={selectedSellerId}
              onClearSellerFilter={() => setSelectedSellerId(null)}
              initialStatusFilter={productInitialStatusFilter}
            />
          )}

          {/* TAB: PROMOTIONAL OFFERS */}
          {activeTab === 'offers' && (
            <AdminOffersTab />
          )}

          {/* TAB: CUSTOMER SUPPORT QUERIES */}
          {activeTab === 'queries' && (
            <AdminQueriesTab
              key={`queries-${queriesInitialStatus}`}
              initialStatus={queriesInitialStatus}
              onRefreshOverview={fetchStats}
            />
          )}

          {/* TAB 6: CATEGORIES */}
          {activeTab === 'categories' && <AdminCategoriesTab />}

          {/* TAB: REVIEWS & RATINGS */}
          {activeTab === 'reviews' && <AdminReviewsTab />}

          {/* UNIFIED MARKETPLACE ANALYTICS (Sales, Sellers, Products) */}
          {(activeTab === 'analytics' ||
            activeTab === 'analytics-sales' ||
            activeTab === 'analytics-sellers' ||
            activeTab === 'analytics-products') && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: '1.25rem' }}>
                <div className="admin-filter-tabs" role="tablist" aria-label="Analytics categories">
                  <button
                    type="button"
                    className={`admin-tab-btn ${effectiveAnalyticsSubTab === 'sales' ? 'is-active' : ''}`}
                    onClick={() => setUserSelectedAnalyticsSubTab('sales')}
                  >
                    Sales Analytics
                  </button>
                  <button
                    type="button"
                    className={`admin-tab-btn ${effectiveAnalyticsSubTab === 'sellers' ? 'is-active' : ''}`}
                    onClick={() => setUserSelectedAnalyticsSubTab('sellers')}
                  >
                    Seller Analytics
                  </button>
                  <button
                    type="button"
                    className={`admin-tab-btn ${effectiveAnalyticsSubTab === 'products' ? 'is-active' : ''}`}
                    onClick={() => setUserSelectedAnalyticsSubTab('products')}
                  >
                    Product Analytics
                  </button>
                </div>

                {effectiveAnalyticsSubTab === 'sales' && (
                  <AdminSalesAnalyticsTab
                    stats={stats}
                    isLoading={isLoadingStats}
                    dateRangeStart={statsDateRange.start}
                    dateRangeEnd={statsDateRange.end}
                    onDateRangeChange={(start, end) => {
                      setIsLoadingStats(true)
                      setStatsDateRange({ start, end })
                    }}
                    onNavigateToOrders={handleNavigateToOrders}
                  />
                )}
                {effectiveAnalyticsSubTab === 'sellers' && (
                  <AdminSellerAnalyticsTab
                    stats={stats}
                    isLoading={isLoadingStats}
                    selectedSellerId={selectedAnalyticsSellerId}
                    onClearSelectedSeller={() => setSelectedAnalyticsSellerId(null)}
                    dateRangeStart={statsDateRange.start}
                    dateRangeEnd={statsDateRange.end}
                    onDateRangeChange={(start, end) => {
                      setIsLoadingStats(true)
                      setStatsDateRange({ start, end })
                    }}
                    onNavigateToSellers={() => {
                      setUserRoleFilter('SELLER')
                      setActiveTab('users')
                    }}
                    onNavigateToApplications={handleNavigateToApplications}
                  />
                )}
                {effectiveAnalyticsSubTab === 'products' && (
                  <AdminProductAnalyticsTab
                    stats={stats}
                    isLoading={isLoadingStats}
                    selectedProductId={selectedAnalyticsProductId}
                    onClearSelectedProduct={() => setSelectedAnalyticsProductId(null)}
                    dateRangeStart={statsDateRange.start}
                    dateRangeEnd={statsDateRange.end}
                    onDateRangeChange={(start, end) => {
                      setIsLoadingStats(true)
                      setStatsDateRange({ start, end })
                    }}
                    onNavigateToProducts={() => setActiveTab('products')}
                    onNavigateToCategories={() => setActiveTab('categories')}
                  />
                )}
              </div>
            )}

          {/* TAB 8: AUDIT LOGS */}
          {activeTab === 'audit-logs' && <AdminAuditLogsTab />}

          {/* TAB: NOTIFICATION MONITORING & MANAGEMENT */}
          {activeTab === 'notifications' && (
            <AdminNotificationMonitoring onRefreshParent={fetchStats} />
          )}

          {/* TAB 9: PLATFORM SETTINGS */}
          {activeTab === 'settings' && <AdminSettingsTab />}
        </div>
      </main>
    </div>
  )
}
