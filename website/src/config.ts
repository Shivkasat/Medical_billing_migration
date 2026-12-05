// Single place to change contact details used across the site.
// CONTACT_EMAIL is where the "Get a Demo" form opens the visitor's mail app.
export const CONTACT_EMAIL = 'shivkasat477@gmail.com'
export const SITE_NAME = 'Medverse'

// Where the "Log in" link goes. On a host that serves both the landing and the app (localhost) "/login" is right.
// On a separate marketing host use the full app address, e.g. 'https://app.your-domain.com/login'.
export const APP_LOGIN_URL = '/login'

// Set this to the published stable Windows installer URL when building the marketing site.
export const WINDOWS_DOWNLOAD_URL = import.meta.env.VITE_MEDVERSE_WINDOWS_DOWNLOAD_URL?.trim() || null
