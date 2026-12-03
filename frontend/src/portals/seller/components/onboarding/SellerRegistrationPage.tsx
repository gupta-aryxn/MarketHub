import { useState, useEffect, useId } from 'react'
import { ThemeToggle } from '../../../../shared/components/ThemeToggle'
import * as sellerService from '../../services/sellerService'
import * as authService from '../../../../shared/services/authService'
import type { AuthUser } from '../../../../shared/types/auth'
import type { SellerDraftPayload } from '../../types'
import '../../../../styles/components/SellerRegistrationPage.css'

interface SellerRegistrationPageProps {
  currentUser: AuthUser | null
  onNavigateHome: () => void
  onOpenLogin: () => void
  onSaveAndExit?: (updatedUser?: AuthUser) => void
  onApplicationSubmitted?: (updatedUser?: AuthUser) => void
  onGoToDashboard?: () => void
}

const AVAILABLE_CATEGORIES = [
  'Electronics',
  'Fashion & Apparel',
  'Home & Living',
  'Books & Stationery',
  'Handcrafted & Artisan',
  'Beauty & Personal Care',
  'Gourmet & Food',
  'Sports & Fitness',
  'Toys & Baby Products',
  'Jewelry & Accessories',
]

const BUSINESS_TYPES = [
  'Individual',
  'Proprietorship',
  'Partnership',
  'Company',
]

// Regex format helpers
const GSTIN_REGEX = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$/
const PAN_REGEX = /^[A-Z]{5}[0-9]{4}[A-Z]{1}$/
const PINCODE_REGEX = /^[1-9][0-9]{5}$/
const PHONE_REGEX = /^\+?[0-9]{10,15}$/

export function SellerRegistrationPage({
  currentUser,
  onNavigateHome,
  onOpenLogin,
  onSaveAndExit,
  onApplicationSubmitted,
  onGoToDashboard,
}: SellerRegistrationPageProps) {
  const formIdPrefix = useId()
  // Step tracker: 1, 2, 3, 4, or 'CONFIRMED'
  const [step, setStep] = useState<1 | 2 | 3 | 4 | 'CONFIRMED'>(1)

  // Form State
  // Step 1: Basic Account Details
  const [fullName, setFullName] = useState(currentUser?.name || '')
  const [email, setEmail] = useState(currentUser?.email || '')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [mobileNumber, setMobileNumber] = useState('')

  // Step 2: Business Details
  const [shopName, setShopName] = useState('')
  const [businessType, setBusinessType] = useState('Individual')
  const [gstin, setGstin] = useState('')
  const [panNumber, setPanNumber] = useState('')
  const [businessEmail, setBusinessEmail] = useState('')
  const [businessPhone, setBusinessPhone] = useState('')

  // Step 3: Business Address
  const [businessAddress, setBusinessAddress] = useState('')
  const [city, setCity] = useState('')
  const [state, setState] = useState('')
  const [pincode, setPincode] = useState('')
  const [country] = useState('India')
  const [sameAsBusinessAddress, setSameAsBusinessAddress] = useState(true)
  const [pickupAddress, setPickupAddress] = useState('')

  // Step 4: Seller Profile & Terms
  const [selectedCategories, setSelectedCategories] = useState<string[]>([])
  const [businessDescription, setBusinessDescription] = useState('')
  const [agreeTerms, setAgreeTerms] = useState(false)

  // Validation & Error Handling
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [submissionError, setSubmissionError] = useState<string | null>(null)
  const [draftNotice, setDraftNotice] = useState<string | null>(null)
  const [isSubmitting, setIsSubmitting] = useState(false)
  const [isSavingDraft, setIsSavingDraft] = useState(false)

  // Auto-restore saved draft if applicant is logged in
  useEffect(() => {
    if (!currentUser) return
    let isMounted = true

    sellerService
      .getSellerDraft()
      .then((res) => {
        if (!isMounted || !res || !res.data) return

        const d = res.data
        if (d.name) setFullName(d.name)
        if (d.email) setEmail(d.email)
        if (d.phone) setMobileNumber(d.phone)
        if (d.shop_name) setShopName(d.shop_name)
        if (d.business_type) setBusinessType(d.business_type)
        if (d.gstin) setGstin(d.gstin)
        if (d.pan_number) setPanNumber(d.pan_number)
        if (d.business_email) setBusinessEmail(d.business_email)
        if (d.business_phone) setBusinessPhone(d.business_phone)
        if (d.business_address) setBusinessAddress(d.business_address)
        if (d.city) setCity(d.city)
        if (d.state) setState(d.state)
        if (d.pincode) setPincode(d.pincode)
        if (d.pickup_address) {
          setPickupAddress(d.pickup_address)
          setSameAsBusinessAddress(d.pickup_address === d.business_address)
        }
        if (d.categories && Array.isArray(d.categories) && d.categories.length > 0) {
          setSelectedCategories(d.categories)
        }
        if (d.business_description) setBusinessDescription(d.business_description)

        if (res.has_draft) {
          const savedStep = res.current_step as 1 | 2 | 3 | 4
          if (savedStep && savedStep >= 1 && savedStep <= 4) {
            setStep(savedStep)
            setDraftNotice(`Restored your saved progress (Step ${savedStep} of 4).`)
          }
        } else {
          setStep(1)
          setDraftNotice('Pre-filled previous application details. Please review, update, and submit.')
        }
      })
      .catch(() => {
        // Silently skip if no draft
      })

    return () => {
      isMounted = false
    }
  }, [currentUser])

  // Category toggle
  const toggleCategory = (cat: string) => {
    setSelectedCategories((prev) =>
      prev.includes(cat) ? prev.filter((c) => c !== cat) : [...prev, cat]
    )
  }

  // Step 1 Validation
  const validateStep1 = (): boolean => {
    const errs: Record<string, string> = {}
    if (!fullName.trim() || fullName.trim().length < 2) {
      errs.fullName = 'Full Name must be at least 2 characters.'
    }
    if (!email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      errs.email = 'Please provide a valid email address.'
    }
    if (!currentUser) {
      if (!password || password.length < 8) {
        errs.password = 'Password must be at least 8 characters long.'
      }
      if (password !== confirmPassword) {
        errs.confirmPassword = 'Passwords do not match.'
      }
    }
    const cleanMobile = mobileNumber.replace(/[\s-]/g, '')
    if (!cleanMobile || !PHONE_REGEX.test(cleanMobile)) {
      errs.mobileNumber = 'Please enter a valid 10-15 digit mobile number.'
    }

    setErrors(errs)
    return Object.keys(errs).length === 0
  }

  // Step 2 Validation
  const validateStep2 = (): boolean => {
    const errs: Record<string, string> = {}
    if (!shopName.trim() || shopName.trim().length < 2) {
      errs.shopName = 'Business / Shop Name must be between 2 and 100 characters.'
    }
    if (gstin.trim()) {
      const cleanGstin = gstin.trim().toUpperCase()
      if (!GSTIN_REGEX.test(cleanGstin)) {
        errs.gstin = 'Invalid GSTIN format (e.g. 22AAAAA0000A1Z5).'
      }
    }
    if (panNumber.trim()) {
      const cleanPan = panNumber.trim().toUpperCase()
      if (!PAN_REGEX.test(cleanPan)) {
        errs.panNumber = 'Invalid PAN format (e.g. ABCDE1234F).'
      }
    }
    if (businessEmail.trim() && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(businessEmail.trim())) {
      errs.businessEmail = 'Please provide a valid business email address.'
    }
    if (businessPhone.trim()) {
      const cleanBizPhone = businessPhone.replace(/[\s-]/g, '')
      if (!PHONE_REGEX.test(cleanBizPhone)) {
        errs.businessPhone = 'Please provide a valid 10-15 digit phone number.'
      }
    }

    setErrors(errs)
    return Object.keys(errs).length === 0
  }

  // Step 3 Validation
  const validateStep3 = (): boolean => {
    const errs: Record<string, string> = {}
    if (!businessAddress.trim() || businessAddress.trim().length < 5) {
      errs.businessAddress = 'Please provide a complete business address.'
    }
    if (!city.trim()) errs.city = 'City is required.'
    if (!state.trim()) errs.state = 'State is required.'
    if (!pincode.trim() || !PINCODE_REGEX.test(pincode.trim())) {
      errs.pincode = 'Please enter a valid 6-digit PIN code (e.g., 560001).'
    }
    if (!sameAsBusinessAddress && (!pickupAddress.trim() || pickupAddress.trim().length < 5)) {
      errs.pickupAddress = 'Please provide a pickup / warehouse address.'
    }

    setErrors(errs)
    return Object.keys(errs).length === 0
  }

  // Step 4 Validation
  const validateStep4 = (): boolean => {
    const errs: Record<string, string> = {}
    if (selectedCategories.length === 0) {
      errs.categories = 'Please select at least one product category.'
    }
    if (!agreeTerms) {
      errs.agreeTerms = 'You must accept the Seller Agreement and Privacy Policy to submit.'
    }

    setErrors(errs)
    return Object.keys(errs).length === 0
  }

  // Step Navigation Handlers
  const handleNext = () => {
    setSubmissionError(null)
    let nextStep: 1 | 2 | 3 | 4 | null = null
    if (step === 1 && validateStep1()) nextStep = 2
    else if (step === 2 && validateStep2()) nextStep = 3
    else if (step === 3 && validateStep3()) nextStep = 4

    if (nextStep) {
      setStep(nextStep)
      // Auto-save progress in background if credentials or user present
      if (currentUser || (email && password && password.length >= 8)) {
        sellerService
          .saveSellerDraft({
            name: fullName.trim() || undefined,
            email: email.trim().toLowerCase() || undefined,
            password: password || undefined,
            phone: mobileNumber.replace(/[\s-]/g, '') || undefined,
            shop_name: shopName.trim() || undefined,
            business_type: businessType || undefined,
            gstin: gstin.trim() ? gstin.trim().toUpperCase() : undefined,
            pan_number: panNumber.trim() ? panNumber.trim().toUpperCase() : undefined,
            business_email: businessEmail.trim() ? businessEmail.trim().toLowerCase() : undefined,
            business_phone: businessPhone.trim() ? businessPhone.replace(/[\s-]/g, '') : undefined,
            business_address: businessAddress.trim() || undefined,
            city: city.trim() || undefined,
            state: state.trim() || undefined,
            pincode: pincode.trim() || undefined,
            country: country,
            pickup_address: sameAsBusinessAddress ? businessAddress.trim() : pickupAddress.trim(),
            categories: selectedCategories.length > 0 ? selectedCategories : undefined,
            business_description: businessDescription.trim() || undefined,
            current_step: nextStep,
          })
          .then((res) => {
            if (res?.access_token) {
              authService.saveToken(res.access_token)
            }
          })
          .catch(() => {})
      }
    }
  }

  const handlePrev = () => {
    setSubmissionError(null)
    setErrors({})
    if (step === 2) setStep(1)
    else if (step === 3) setStep(2)
    else if (step === 4) setStep(3)
  }

  // Save & Exit Handler
  const handleSaveAndExit = async () => {
    setSubmissionError(null)

    // If guest on step 1: must validate at least name, email and password to create their account
    if (!currentUser) {
      const errs: Record<string, string> = {}
      if (!fullName.trim() || fullName.trim().length < 2) {
        errs.fullName = 'Full Name must be at least 2 characters to save your draft.'
      }
      if (!email.trim() || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
        errs.email = 'Valid email address is required to create your account and save your draft.'
      }
      if (!password || password.length < 8) {
        errs.password = 'Password must be at least 8 characters long.'
      }
      if (password !== confirmPassword) {
        errs.confirmPassword = 'Passwords do not match.'
      }
      if (Object.keys(errs).length > 0) {
        setErrors(errs)
        setSubmissionError('Please provide basic account credentials (name, email, password) to save your draft securely.')
        return
      }
    }

    setIsSavingDraft(true)
    try {
      const payload: SellerDraftPayload = {
        name: fullName.trim() || undefined,
        email: email.trim().toLowerCase() || undefined,
        password: password || undefined,
        phone: mobileNumber.replace(/[\s-]/g, '') || undefined,
        shop_name: shopName.trim() || undefined,
        business_type: businessType || undefined,
        gstin: gstin.trim() ? gstin.trim().toUpperCase() : undefined,
        pan_number: panNumber.trim() ? panNumber.trim().toUpperCase() : undefined,
        business_email: businessEmail.trim() ? businessEmail.trim().toLowerCase() : undefined,
        business_phone: businessPhone.trim() ? businessPhone.replace(/[\s-]/g, '') : undefined,
        business_address: businessAddress.trim() || undefined,
        city: city.trim() || undefined,
        state: state.trim() || undefined,
        pincode: pincode.trim() || undefined,
        country: country,
        pickup_address: sameAsBusinessAddress ? businessAddress.trim() : pickupAddress.trim(),
        categories: selectedCategories.length > 0 ? selectedCategories : undefined,
        business_description: businessDescription.trim() || undefined,
        current_step: step === 'CONFIRMED' ? 4 : step,
      }

      const res = await sellerService.saveSellerDraft(payload)

      if (res.access_token) {
        authService.saveToken(res.access_token)
      }

      if (onSaveAndExit) {
        onSaveAndExit(res.user as AuthUser | undefined)
      } else {
        onNavigateHome()
      }
    } catch (err: unknown) {
      if (err instanceof sellerService.SellerApiError) {
        setSubmissionError(err.message)
      } else if (err instanceof Error) {
        setSubmissionError(err.message)
      } else {
        setSubmissionError('Failed to save draft. Please try again.')
      }
    } finally {
      setIsSavingDraft(false)
    }
  }

  // Final Form Submission
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setSubmissionError(null)

    if (!validateStep4()) return

    setIsSubmitting(true)
    try {
      const payload = {
        name: fullName.trim(),
        email: email.trim().toLowerCase(),
        password: password || undefined,
        phone: mobileNumber.replace(/[\s-]/g, ''),
        shop_name: shopName.trim(),
        business_type: businessType,
        gstin: gstin.trim() ? gstin.trim().toUpperCase() : undefined,
        pan_number: panNumber.trim() ? panNumber.trim().toUpperCase() : undefined,
        business_email: businessEmail.trim() ? businessEmail.trim().toLowerCase() : undefined,
        business_phone: businessPhone.trim() ? businessPhone.replace(/[\s-]/g, '') : undefined,
        business_address: businessAddress.trim(),
        city: city.trim(),
        state: state.trim(),
        pincode: pincode.trim(),
        country: country,
        pickup_address: sameAsBusinessAddress ? businessAddress.trim() : pickupAddress.trim(),
        categories: selectedCategories,
        business_description: businessDescription.trim() || undefined,
        agree_terms: agreeTerms,
      }

      const res = await sellerService.registerAsSeller(payload)
      if (res?.access_token) {
        authService.saveToken(res.access_token)
      }

      // Application submitted successfully -> display confirmation screen
      setStep('CONFIRMED')
      if (onApplicationSubmitted) {
        onApplicationSubmitted(res?.user)
      }
    } catch (err: unknown) {
      if (err instanceof sellerService.SellerApiError) {
        setSubmissionError(err.message)
      } else if (err instanceof Error) {
        setSubmissionError(err.message)
      } else {
        setSubmissionError('An unexpected error occurred during submission. Please try again.')
      }
    } finally {
      setIsSubmitting(false)
    }
  }

  return (
    <div className="seller-reg-page">
      {/* Top Header */}
      <header className="seller-reg-header">
        <div className="seller-reg-header-inner">
          <button
            type="button"
            className="seller-reg-brand"
            onClick={onNavigateHome}
            style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 0 }}
          >
            <span>MarketHub</span>
            <span className="seller-reg-brand-dot" />
          </button>

          <div className="seller-reg-header-actions">
            <button
              type="button"
              className="seller-reg-nav-link"
              onClick={onNavigateHome}
            >
              ← Back to Home
            </button>

            {!currentUser && (
              <button
                type="button"
                className="seller-reg-nav-link seller-reg-login-btn"
                onClick={onOpenLogin}
              >
                Log In
              </button>
            )}

            <ThemeToggle />
          </div>
        </div>
      </header>

      {/* Main Container */}
      <main className="seller-reg-main">
        {step === 'CONFIRMED' ? (
          /* =========================================================================
             3. Application Submission Confirmation
             (Exact required text, no status tracking buttons, no tracking page)
             ========================================================================= */
          <div className="seller-reg-success-card">
            <div className="seller-reg-success-icon">
              <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                <polyline points="20 6 9 17 4 12" />
              </svg>
            </div>

            <h1 className="seller-reg-success-title">
              Application Submitted Successfully!
            </h1>

            <p className="seller-reg-success-lead">
              Thank you for your interest in becoming a MarketHub seller.
            </p>

            <div className="seller-reg-success-body">
              <p>
                Our team will carefully review your application. If your application is approved, we will contact you using your registered email address or phone number with the next steps to activate your seller account.
              </p>
              <p>
                If we are unable to approve your application, we will notify you of the decision and provide the reason for rejection.
              </p>
              <p style={{ fontWeight: 600, color: 'var(--text-primary)' }}>
                Thank you for choosing MarketHub!
              </p>
            </div>

            <div className="seller-reg-success-actions">
              <button
                type="button"
                className="seller-reg-btn-submit"
                onClick={() => {
                  if (onGoToDashboard) {
                    onGoToDashboard()
                  } else {
                    onNavigateHome()
                  }
                }}
              >
                Go to Seller Dashboard
              </button>
            </div>
          </div>
        ) : (
          /* =========================================================================
             1. Multi-Step Dedicated Registration Form
             ========================================================================= */
          <>
            <div className="seller-reg-intro">
              <span className="seller-reg-badge">MarketHub Seller Portal</span>
              <h1 className="seller-reg-title">Become a MarketHub Seller</h1>
              <p className="seller-reg-subtitle">
                Join our curated community of verified independent artisans, boutique brands, and local merchants.
              </p>
            </div>

            {/* Stepper Progress */}
            <div className="seller-reg-stepper" aria-label="Registration Progress">
              {[
                { num: 1, label: 'Account Details' },
                { num: 2, label: 'Business Details' },
                { num: 3, label: 'Business Address' },
                { num: 4, label: 'Profile & Review' },
              ].map((s) => {
                const isActive = step === s.num
                const isCompleted = step > s.num
                return (
                  <div
                    key={s.num}
                    className={`seller-reg-step-item ${isActive ? 'is-active' : ''} ${isCompleted ? 'is-completed' : ''}`}
                  >
                    <div className="seller-reg-step-circle">
                      {isCompleted ? '✓' : s.num}
                    </div>
                    <span className="seller-reg-step-label">{s.label}</span>
                  </div>
                )
              })}
            </div>

            {/* Draft Restored Banner */}
            {draftNotice && (
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.65rem',
                  padding: '0.85rem 1.25rem',
                  backgroundColor: 'rgba(200, 241, 105, 0.12)',
                  border: '1px solid var(--color-lime)',
                  borderRadius: 'var(--radius-sm)',
                  color: 'var(--text-primary)',
                  marginBottom: '1.5rem',
                  fontSize: '0.9rem',
                  fontWeight: 500,
                }}
                role="status"
              >
                <span style={{ color: 'var(--color-lime-dark)', fontWeight: 700 }}>✓</span>
                <span>{draftNotice}</span>
              </div>
            )}

            {/* Error Banner */}
            {submissionError && (
              <div className="seller-reg-alert-error" role="alert">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" style={{ flexShrink: 0, marginTop: '2px' }}>
                  <circle cx="12" cy="12" r="10" />
                  <line x1="12" y1="8" x2="12" y2="12" />
                  <line x1="12" y1="16" x2="12.01" y2="16" />
                </svg>
                <div>
                  <strong>Application Notice: </strong>
                  <span>{submissionError}</span>
                </div>
              </div>
            )}

            <form onSubmit={handleSubmit} noValidate>
              <div className="seller-reg-card">
                {/* -------------------------------------------------------------
                   STEP 1: Basic Account Details
                   ------------------------------------------------------------- */}
                {step === 1 && (
                  <div>
                    <h2 className="seller-reg-section-title">Step 1 — Basic Account Details</h2>
                    <p className="seller-reg-section-desc">
                      Create your credentials to manage your store and access administrative updates.
                    </p>

                    <div className="seller-reg-grid">
                      <div className="seller-reg-field seller-reg-grid-full">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-fullName`}>
                          <span>Full Name <span className="seller-reg-req">*</span></span>
                        </label>
                        <input
                          id={`${formIdPrefix}-fullName`}
                          type="text"
                          className={`seller-reg-input ${errors.fullName ? 'is-error' : ''}`}
                          value={fullName}
                          onChange={(e) => setFullName(e.target.value)}
                          placeholder="e.g., Rajesh Sharma"
                          required
                        />
                        {errors.fullName && <div className="seller-reg-error-msg">{errors.fullName}</div>}
                      </div>

                      <div className="seller-reg-field seller-reg-grid-full">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-email`}>
                          <span>Email Address <span className="seller-reg-req">*</span></span>
                        </label>
                        <input
                          id={`${formIdPrefix}-email`}
                          type="email"
                          className={`seller-reg-input ${errors.email ? 'is-error' : ''}`}
                          value={email}
                          onChange={(e) => setEmail(e.target.value)}
                          placeholder="e.g., rajesh@example.com"
                          required
                        />
                        {errors.email && <div className="seller-reg-error-msg">{errors.email}</div>}
                        <div className="seller-reg-hint">Used for official application notifications and seller updates.</div>
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-password`}>
                          <span>Password <span className="seller-reg-req">*</span></span>
                        </label>
                        <input
                          id={`${formIdPrefix}-password`}
                          type="password"
                          className={`seller-reg-input ${errors.password ? 'is-error' : ''}`}
                          value={password}
                          onChange={(e) => setPassword(e.target.value)}
                          placeholder="Min 8 characters"
                          required
                        />
                        {errors.password && <div className="seller-reg-error-msg">{errors.password}</div>}
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-confirmPassword`}>
                          <span>Confirm Password <span className="seller-reg-req">*</span></span>
                        </label>
                        <input
                          id={`${formIdPrefix}-confirmPassword`}
                          type="password"
                          className={`seller-reg-input ${errors.confirmPassword ? 'is-error' : ''}`}
                          value={confirmPassword}
                          onChange={(e) => setConfirmPassword(e.target.value)}
                          placeholder="Re-enter password"
                          required
                        />
                        {errors.confirmPassword && <div className="seller-reg-error-msg">{errors.confirmPassword}</div>}
                      </div>

                      <div className="seller-reg-field seller-reg-grid-full">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-mobileNumber`}>
                          <span>Mobile Number <span className="seller-reg-req">*</span></span>
                        </label>
                        <input
                          id={`${formIdPrefix}-mobileNumber`}
                          type="tel"
                          className={`seller-reg-input ${errors.mobileNumber ? 'is-error' : ''}`}
                          value={mobileNumber}
                          onChange={(e) => setMobileNumber(e.target.value)}
                          placeholder="e.g., +91 9876543210"
                          required
                        />
                        {errors.mobileNumber && <div className="seller-reg-error-msg">{errors.mobileNumber}</div>}
                      </div>
                    </div>
                  </div>
                )}

                {/* -------------------------------------------------------------
                   STEP 2: Business Details
                   ------------------------------------------------------------- */}
                {step === 2 && (
                  <div>
                    <h2 className="seller-reg-section-title">Step 2 — Business Details</h2>
                    <p className="seller-reg-section-desc">
                      Tell us about your brand, enterprise structure, and tax identification where applicable.
                    </p>

                    <div className="seller-reg-grid">
                      <div className="seller-reg-field seller-reg-grid-full">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-shopName`}>
                          <span>Business / Shop Name <span className="seller-reg-req">*</span></span>
                        </label>
                        <input
                          id={`${formIdPrefix}-shopName`}
                          type="text"
                          className={`seller-reg-input ${errors.shopName ? 'is-error' : ''}`}
                          value={shopName}
                          onChange={(e) => setShopName(e.target.value)}
                          placeholder="e.g., The Artisan Guild"
                          required
                        />
                        {errors.shopName && <div className="seller-reg-error-msg">{errors.shopName}</div>}
                      </div>

                      <div className="seller-reg-field seller-reg-grid-full">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-businessType`}>
                          <span>Business Type <span className="seller-reg-req">*</span></span>
                        </label>
                        <select
                          id={`${formIdPrefix}-businessType`}
                          className="seller-reg-select"
                          value={businessType}
                          onChange={(e) => setBusinessType(e.target.value)}
                        >
                          {BUSINESS_TYPES.map((t) => (
                            <option key={t} value={t}>{t}</option>
                          ))}
                        </select>
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-gstin`}>
                          <span>GSTIN</span>
                          <span className="seller-reg-opt">Optional where legally not required</span>
                        </label>
                        <input
                          id={`${formIdPrefix}-gstin`}
                          type="text"
                          maxLength={15}
                          className={`seller-reg-input ${errors.gstin ? 'is-error' : ''}`}
                          value={gstin}
                          onChange={(e) => setGstin(e.target.value.toUpperCase())}
                          placeholder="e.g., 22AAAAA0000A1Z5"
                        />
                        {errors.gstin && <div className="seller-reg-error-msg">{errors.gstin}</div>}
                        <div className="seller-reg-hint">15-character alphanumeric GSTIN format.</div>
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-panNumber`}>
                          <span>PAN Number</span>
                          <span className="seller-reg-opt">Where applicable</span>
                        </label>
                        <input
                          id={`${formIdPrefix}-panNumber`}
                          type="text"
                          maxLength={10}
                          className={`seller-reg-input ${errors.panNumber ? 'is-error' : ''}`}
                          value={panNumber}
                          onChange={(e) => setPanNumber(e.target.value.toUpperCase())}
                          placeholder="e.g., ABCDE1234F"
                        />
                        {errors.panNumber && <div className="seller-reg-error-msg">{errors.panNumber}</div>}
                        <div className="seller-reg-hint">10-character alphanumeric PAN format.</div>
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-businessEmail`}>
                          <span>Business Email</span>
                          <span className="seller-reg-opt">Optional</span>
                        </label>
                        <input
                          id={`${formIdPrefix}-businessEmail`}
                          type="email"
                          className={`seller-reg-input ${errors.businessEmail ? 'is-error' : ''}`}
                          value={businessEmail}
                          onChange={(e) => setBusinessEmail(e.target.value)}
                          placeholder="e.g., support@artisanguild.com"
                        />
                        {errors.businessEmail && <div className="seller-reg-error-msg">{errors.businessEmail}</div>}
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-businessPhone`}>
                          <span>Business Phone Number</span>
                          <span className="seller-reg-opt">Optional</span>
                        </label>
                        <input
                          id={`${formIdPrefix}-businessPhone`}
                          type="tel"
                          className={`seller-reg-input ${errors.businessPhone ? 'is-error' : ''}`}
                          value={businessPhone}
                          onChange={(e) => setBusinessPhone(e.target.value)}
                          placeholder="e.g., +91 8012345678"
                        />
                        {errors.businessPhone && <div className="seller-reg-error-msg">{errors.businessPhone}</div>}
                      </div>
                    </div>
                  </div>
                )}

                {/* -------------------------------------------------------------
                   STEP 3: Business Address
                   ------------------------------------------------------------- */}
                {step === 3 && (
                  <div>
                    <h2 className="seller-reg-section-title">Step 3 — Business Address</h2>
                    <p className="seller-reg-section-desc">
                      Provide your official operating address and warehouse fulfillment details.
                    </p>

                    <div className="seller-reg-grid">
                      <div className="seller-reg-field seller-reg-grid-full">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-businessAddress`}>
                          <span>Office / Business Address <span className="seller-reg-req">*</span></span>
                        </label>
                        <textarea
                          id={`${formIdPrefix}-businessAddress`}
                          rows={2}
                          className={`seller-reg-textarea ${errors.businessAddress ? 'is-error' : ''}`}
                          value={businessAddress}
                          onChange={(e) => setBusinessAddress(e.target.value)}
                          placeholder="Unit, building number, street name, locality"
                          required
                        />
                        {errors.businessAddress && <div className="seller-reg-error-msg">{errors.businessAddress}</div>}
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-city`}>
                          <span>City <span className="seller-reg-req">*</span></span>
                        </label>
                        <input
                          id={`${formIdPrefix}-city`}
                          type="text"
                          className={`seller-reg-input ${errors.city ? 'is-error' : ''}`}
                          value={city}
                          onChange={(e) => setCity(e.target.value)}
                          placeholder="e.g., Bengaluru"
                          required
                        />
                        {errors.city && <div className="seller-reg-error-msg">{errors.city}</div>}
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-state`}>
                          <span>State <span className="seller-reg-req">*</span></span>
                        </label>
                        <input
                          id={`${formIdPrefix}-state`}
                          type="text"
                          className={`seller-reg-input ${errors.state ? 'is-error' : ''}`}
                          value={state}
                          onChange={(e) => setState(e.target.value)}
                          placeholder="e.g., Karnataka"
                          required
                        />
                        {errors.state && <div className="seller-reg-error-msg">{errors.state}</div>}
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-pincode`}>
                          <span>PIN Code <span className="seller-reg-req">*</span></span>
                        </label>
                        <input
                          id={`${formIdPrefix}-pincode`}
                          type="text"
                          maxLength={6}
                          className={`seller-reg-input ${errors.pincode ? 'is-error' : ''}`}
                          value={pincode}
                          onChange={(e) => setPincode(e.target.value)}
                          placeholder="e.g., 560001"
                          required
                        />
                        {errors.pincode && <div className="seller-reg-error-msg">{errors.pincode}</div>}
                      </div>

                      <div className="seller-reg-field">
                        <label className="seller-reg-label" htmlFor={`${formIdPrefix}-country`}>
                          <span>Country</span>
                        </label>
                        <input
                          id={`${formIdPrefix}-country`}
                          type="text"
                          className="seller-reg-input"
                          value={country}
                          disabled
                        />
                      </div>

                      {/* Pickup Address Checkbox */}
                      <div className="seller-reg-grid-full">
                        <label className="seller-reg-checkbox-toggle">
                          <input
                            type="checkbox"
                            checked={sameAsBusinessAddress}
                            onChange={(e) => setSameAsBusinessAddress(e.target.checked)}
                          />
                          <span style={{ fontSize: '0.88rem', fontWeight: 600, color: 'var(--text-primary)' }}>
                            Use the same address for pickup / warehouse fulfillment
                          </span>
                        </label>
                      </div>

                      {!sameAsBusinessAddress && (
                        <div className="seller-reg-field seller-reg-grid-full">
                          <label className="seller-reg-label" htmlFor={`${formIdPrefix}-pickupAddress`}>
                            <span>Pickup / Warehouse Address <span className="seller-reg-req">*</span></span>
                          </label>
                          <textarea
                            id={`${formIdPrefix}-pickupAddress`}
                            rows={2}
                            className={`seller-reg-textarea ${errors.pickupAddress ? 'is-error' : ''}`}
                            value={pickupAddress}
                            onChange={(e) => setPickupAddress(e.target.value)}
                            placeholder="Complete address where courier partners will pick up orders"
                            required
                          />
                          {errors.pickupAddress && <div className="seller-reg-error-msg">{errors.pickupAddress}</div>}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* -------------------------------------------------------------
                   STEP 4: Seller Profile & Review
                   ------------------------------------------------------------- */}
                {step === 4 && (
                  <div>
                    <h2 className="seller-reg-section-title">Step 4 — Seller Profile &amp; Final Review</h2>
                    <p className="seller-reg-section-desc">
                      Select your merchandizing categories, review your application, and accept the platform terms.
                    </p>

                    {/* Product Categories */}
                    <div style={{ marginBottom: '1.5rem' }}>
                      <label className="seller-reg-label">
                        <span>Product Categories You Intend to Sell <span className="seller-reg-req">*</span></span>
                      </label>
                      <div className="seller-reg-categories-wrap">
                        {AVAILABLE_CATEGORIES.map((cat) => {
                          const isSel = selectedCategories.includes(cat)
                          return (
                            <button
                              key={cat}
                              type="button"
                              className={`seller-reg-category-chip ${isSel ? 'is-selected' : ''}`}
                              onClick={() => toggleCategory(cat)}
                            >
                              <span>{isSel ? '✓' : '+'}</span>
                              <span>{cat}</span>
                            </button>
                          )
                        })}
                      </div>
                      {errors.categories && <div className="seller-reg-error-msg">{errors.categories}</div>}
                    </div>

                    {/* Short Description */}
                    <div style={{ marginBottom: '1.5rem' }}>
                      <label className="seller-reg-label" htmlFor={`${formIdPrefix}-businessDescription`}>
                        <span>Short Business Description</span>
                        <span className="seller-reg-opt">Optional</span>
                      </label>
                      <textarea
                        id={`${formIdPrefix}-businessDescription`}
                        rows={3}
                        maxLength={500}
                        className="seller-reg-textarea"
                        value={businessDescription}
                        onChange={(e) => setBusinessDescription(e.target.value)}
                        placeholder="Tell our review team about your products, brand heritage, and craft techniques..."
                      />
                    </div>

                    {/* Review Summary Card */}
                    <div className="seller-reg-review-summary">
                      {/* Account Summary */}
                      <div className="seller-reg-review-block">
                        <div className="seller-reg-review-header">
                          <span>1. Account Details</span>
                          <button type="button" className="seller-reg-review-edit-btn" onClick={() => setStep(1)}>
                            Edit
                          </button>
                        </div>
                        <div className="seller-reg-review-row">
                          <span className="seller-reg-review-label">Name:</span>
                          <span className="seller-reg-review-val">{fullName}</span>
                        </div>
                        <div className="seller-reg-review-row">
                          <span className="seller-reg-review-label">Email:</span>
                          <span className="seller-reg-review-val">{email}</span>
                        </div>
                        <div className="seller-reg-review-row">
                          <span className="seller-reg-review-label">Mobile:</span>
                          <span className="seller-reg-review-val">{mobileNumber}</span>
                        </div>
                      </div>

                      {/* Business Summary */}
                      <div className="seller-reg-review-block">
                        <div className="seller-reg-review-header">
                          <span>2. Business Details</span>
                          <button type="button" className="seller-reg-review-edit-btn" onClick={() => setStep(2)}>
                            Edit
                          </button>
                        </div>
                        <div className="seller-reg-review-row">
                          <span className="seller-reg-review-label">Shop Name:</span>
                          <span className="seller-reg-review-val">{shopName}</span>
                        </div>
                        <div className="seller-reg-review-row">
                          <span className="seller-reg-review-label">Type:</span>
                          <span className="seller-reg-review-val">{businessType}</span>
                        </div>
                        <div className="seller-reg-review-row">
                          <span className="seller-reg-review-label">GSTIN:</span>
                          <span className="seller-reg-review-val">{gstin || 'Not Applicable / Optional'}</span>
                        </div>
                        <div className="seller-reg-review-row">
                          <span className="seller-reg-review-label">PAN:</span>
                          <span className="seller-reg-review-val">{panNumber || 'Not Provided'}</span>
                        </div>
                      </div>

                      {/* Address Summary */}
                      <div className="seller-reg-review-block">
                        <div className="seller-reg-review-header">
                          <span>3. Addresses</span>
                          <button type="button" className="seller-reg-review-edit-btn" onClick={() => setStep(3)}>
                            Edit
                          </button>
                        </div>
                        <div className="seller-reg-review-row">
                          <span className="seller-reg-review-label">Business:</span>
                          <span className="seller-reg-review-val">
                            {businessAddress}, {city}, {state} - {pincode}, {country}
                          </span>
                        </div>
                        <div className="seller-reg-review-row">
                          <span className="seller-reg-review-label">Pickup:</span>
                          <span className="seller-reg-review-val">
                            {sameAsBusinessAddress ? 'Same as Business Address' : pickupAddress}
                          </span>
                        </div>
                      </div>
                    </div>

                    {/* Agreement Checkbox */}
                    <div style={{ marginTop: '1.25rem' }}>
                      <label className="seller-reg-checkbox-toggle" style={{ backgroundColor: 'transparent' }}>
                        <input
                          type="checkbox"
                          checked={agreeTerms}
                          onChange={(e) => setAgreeTerms(e.target.checked)}
                          required
                        />
                        <span style={{ fontSize: '0.86rem', color: 'var(--text-secondary)' }}>
                          I agree to MarketHub&apos;s <strong style={{ color: 'var(--text-primary)' }}>Seller Terms of Service</strong>, <strong style={{ color: 'var(--text-primary)' }}>Merchant Code of Conduct</strong>, and <strong style={{ color: 'var(--text-primary)' }}>Privacy Policy</strong>.
                        </span>
                      </label>
                      {errors.agreeTerms && <div className="seller-reg-error-msg">{errors.agreeTerms}</div>}
                    </div>
                  </div>
                )}

                {/* Stepper Navigation Buttons */}
                <div className="seller-reg-actions">
                  <div className="seller-reg-actions-left">
                    {step > 1 ? (
                      <button
                        type="button"
                        className="seller-reg-btn-prev"
                        onClick={handlePrev}
                        disabled={isSubmitting || isSavingDraft}
                      >
                        ← Previous
                      </button>
                    ) : (
                      <button
                        type="button"
                        className="seller-reg-btn-prev"
                        onClick={onNavigateHome}
                        disabled={isSubmitting || isSavingDraft}
                      >
                        Cancel
                      </button>
                    )}
                  </div>

                  <div className="seller-reg-actions-right">
                    <button
                      type="button"
                      className="seller-reg-btn-save"
                      onClick={handleSaveAndExit}
                      disabled={isSubmitting || isSavingDraft}
                      title="Save your current progress and exit to resume later"
                    >
                      {isSavingDraft ? (
                        <>
                          <div
                            style={{
                              width: '14px',
                              height: '14px',
                              border: '2px solid rgba(0,0,0,0.2)',
                              borderTopColor: 'currentColor',
                              borderRadius: '50%',
                              animation: 'spin 0.8s linear infinite',
                            }}
                          />
                          <span>Saving Draft...</span>
                        </>
                      ) : (
                        <>
                          <svg
                            width="15"
                            height="15"
                            viewBox="0 0 24 24"
                            fill="none"
                            stroke="currentColor"
                            strokeWidth="2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            aria-hidden="true"
                          >
                            <path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z" />
                            <polyline points="17 21 17 13 7 13 7 21" />
                            <polyline points="7 3 7 8 15 8" />
                          </svg>
                          <span>Save & Exit</span>
                        </>
                      )}
                    </button>

                    {step < 4 ? (
                      <button
                        type="button"
                        className="seller-reg-btn-next"
                        onClick={handleNext}
                        disabled={isSubmitting || isSavingDraft}
                      >
                        Continue →
                      </button>
                    ) : (
                      <button
                        type="submit"
                        className="seller-reg-btn-submit"
                        disabled={isSubmitting || isSavingDraft}
                      >
                        {isSubmitting ? (
                          <>
                            <div
                              style={{
                                width: '16px',
                                height: '16px',
                                border: '2px solid rgba(0,0,0,0.2)',
                                borderTopColor: '#000',
                                borderRadius: '50%',
                                animation: 'spin 0.8s linear infinite',
                              }}
                            />
                            <span>Submitting Application...</span>
                          </>
                        ) : (
                          <span>Submit Application</span>
                        )}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            </form>
          </>
        )}
      </main>
    </div>
  )
}
