// Operator details shown on the legal pages. They come from build-time settings (frontend/.env or the
// hosting dashboard) so nobody has to edit code to publish them. Nothing is made up: until the site
// owner provides a value, the pages show a clearly marked "to be added" placeholder instead.

function env(name: string): string | null {
  const v = (import.meta.env[name] as string | undefined)?.trim()
  return v ? v : null
}

export const LEGAL = {
  /** Person or organisation that runs BookWorm. */
  operator: env('VITE_LEGAL_OPERATOR_NAME'),
  contactEmail: env('VITE_LEGAL_CONTACT_EMAIL'),
  postalAddress: env('VITE_LEGAL_POSTAL_ADDRESS'),
  grievanceOfficer: env('VITE_LEGAL_GRIEVANCE_OFFICER'),
  grievanceEmail: env('VITE_LEGAL_GRIEVANCE_EMAIL'),
  governingLaw: env('VITE_LEGAL_GOVERNING_LAW'),
} as const

export const LEGAL_UPDATED = '4 December 2026'
