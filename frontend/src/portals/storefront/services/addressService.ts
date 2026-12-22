import { ADDRESS_ENDPOINTS } from '../../../shared/constants/auth'
import { authorizedFetch, getToken, handleSessionExpired } from '../../../shared/services/authService'
import type { Address, AddressCreatePayload, AddressUpdatePayload } from '../types/order'

async function authFetch<T>(url: string, options: RequestInit = {}): Promise<T> {
  const token = getToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  }
  if (token) {
    headers['Authorization'] = `Bearer ${token}`
  }

  const res = await authorizedFetch(url, { ...options, headers })
  if (res.status === 401 && token) {
    handleSessionExpired()
  }
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}))
    const msg = errorData.detail || errorData.message || 'Request failed'
    throw new Error(typeof msg === 'string' ? msg : JSON.stringify(msg))
  }
  return res.json()
}

export async function getAddresses(): Promise<Address[]> {
  return authFetch<Address[]>(ADDRESS_ENDPOINTS.LIST)
}

export async function createAddress(payload: AddressCreatePayload): Promise<Address> {
  return authFetch<Address>(ADDRESS_ENDPOINTS.CREATE, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
}

export async function updateAddress(id: number, payload: AddressUpdatePayload): Promise<Address> {
  return authFetch<Address>(ADDRESS_ENDPOINTS.ITEM(id), {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
}

export async function deleteAddress(id: number): Promise<{ message: string }> {
  return authFetch<{ message: string }>(ADDRESS_ENDPOINTS.ITEM(id), {
    method: 'DELETE',
  })
}

export async function setDefaultAddress(id: number): Promise<Address> {
  return authFetch<Address>(ADDRESS_ENDPOINTS.DEFAULT(id), {
    method: 'PATCH',
  })
}

export const addressService = {
  getAddresses,
  createAddress,
  updateAddress,
  deleteAddress,
  setDefaultAddress,
}
