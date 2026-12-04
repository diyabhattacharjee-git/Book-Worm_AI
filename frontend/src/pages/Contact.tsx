import { Flag, Mail, MessageCircle, UserCog } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { LegalPage, LegalSection } from '../components/LegalPage'
import { LegalValue } from '../legal'
import { LEGAL } from '../utils/legal'

function Channel({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <div className="card flex gap-3 p-4">
      <span className="mt-0.5 text-forest" aria-hidden>{icon}</span>
      <div><p className="font-semibold text-ink">{title}</p><div className="text-sm">{children}</div></div>
    </div>
  )
}

export default function Contact() {
  return (
    <LegalPage title="Contact us" intro="The quickest way to get help depends on what you need.">
      <div className="grid gap-3 sm:grid-cols-2">
        <Channel icon={<MessageCircle className="h-5 w-5" />} title="A question about a book for sale">
          Open the listing and write to the seller under <strong>Contact the seller</strong>. Sellers answer their own listings.
        </Channel>
        <Channel icon={<Flag className="h-5 w-5" />} title="A listing or review that breaks the rules">
          Use <strong>Report</strong> on the listing. Our moderators review every report.
        </Channel>
        <Channel icon={<UserCog className="h-5 w-5" />} title="Your account and data">
          Change your details, clear your history or delete your account in <Link to="/settings" className="link">Profile & settings</Link>.
        </Channel>
        <Channel icon={<Mail className="h-5 w-5" />} title="Anything else">
          Email <LegalValue value={LEGAL.contactEmail} label="a contact email address" mail />.
        </Channel>
      </div>

      <LegalSection title="Complaints and grievances">
        <p>Grievance officer: <LegalValue value={LEGAL.grievanceOfficer} label="the grievance officer’s name" /></p>
        <p>Email: <LegalValue value={LEGAL.grievanceEmail} label="the grievance officer’s email address" mail /></p>
        <p>Postal address: <LegalValue value={LEGAL.postalAddress} label="a postal address" /></p>
      </LegalSection>

      <p className="text-sm">See also our <Link to="/terms" className="link">terms of service</Link> and <Link to="/privacy" className="link">privacy policy</Link>.</p>
    </LegalPage>
  )
}
