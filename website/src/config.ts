import desktopRelease from './desktop-release.json'
// Single place to change contact details used across the site.
// CONTACT_EMAIL is where the "Get a Demo" form opens the visitor's mail app.
export const CONTACT_EMAIL = 'shivkasat477@gmail.com'
export const SITE_NAME = 'Mediverese'

// Where the "Log in" link goes. On a host that serves both the landing and the app (localhost) "/login" is right.
// On a separate marketing host use the full app address, e.g. 'https://app.your-domain.com/login'.
const configuredLoginUrl = import.meta.env.VITE_MEDVERSE_APP_LOGIN_URL?.trim()
export const APP_LOGIN_URL = configuredLoginUrl || (import.meta.env.VITE_MEDVERSE_STANDALONE_SITE === 'true' ? null : '/login')

// Published pilot metadata is versioned with the site; environment overrides remain supported.
export const WINDOWS_DOWNLOAD_URL = import.meta.env.VITE_MEDVERSE_WINDOWS_DOWNLOAD_URL?.trim() || desktopRelease.url
export const DESKTOP_DOWNLOAD_VERSION = import.meta.env.VITE_MEDVERSE_DESKTOP_VERSION?.trim() || desktopRelease.version
