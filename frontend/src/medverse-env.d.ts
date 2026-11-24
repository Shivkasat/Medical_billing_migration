// Build flag, replaced by Vite at build time (vite.config.ts `define`). true ONLY in the desktop bundle (`vite build --mode desktop`).
// Owner rule D6: the Super Admin and Sales Executive pages (and the storefront / website builder) never reach a customer, so every
// reference to them sits behind this flag and is removed from the desktop bundle by the minifier. Use the bare name in the
// condition (not a re-exported constant) so the dead branch, including its dynamic import(), is dropped at build time.
declare const __MEDVERSE_DESKTOP__: boolean;
