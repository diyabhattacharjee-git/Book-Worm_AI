import { Link } from 'react-router'
import { Bullets, LegalPage, LegalSection } from '../components/LegalPage'
import { LegalValue } from '../legal'
import { LEGAL, LEGAL_UPDATED } from '../utils/legal'

export default function Privacy() {
  return (
    <LegalPage title="Privacy policy" updated={LEGAL_UPDATED}
      intro="This page explains what BookWorm collects, why, who it is shared with, and how you can remove it.">
      <LegalSection title="Who runs BookWorm">
        <p>BookWorm is run by <LegalValue value={LEGAL.operator} label="the operator’s name" />. You can reach us at <LegalValue value={LEGAL.contactEmail} label="a contact email address" mail />. More ways to get in touch are on the <Link to="/contact" className="link">contact page</Link>.</p>
      </LegalSection>

      <LegalSection title="What we collect">
        <Bullets items={[
          'Account details: your email address, username, display name and password (stored only as a secure hash). If you sign in with Google, we also keep your Google account identifier.',
          'Profile details you choose to add: a photo, a bio, your city or area, and a private contact note.',
          'Reading activity: your bookshelf, ratings, reviews, reading plans, goals, to-do items, preferences, searches, and the books you view, save or dismiss.',
          'Marketplace activity: the listings and photos you post, and messages between buyers and sellers. Location data embedded in photos is removed when they are uploaded.',
          'Assistant conversations: what you ask the reading assistant. These are saved to your account only when you are logged in.',
        ]} />
      </LegalSection>

      <LegalSection title="How we use it">
        <Bullets items={[
          'To run your account and send one-time sign-in and verification codes by email.',
          'To personalise recommendations from your ratings, bookshelf, saves, dismissals and recent searches. We do not infer sensitive personal attributes from what you read.',
          'To let the assistant answer questions about your own bookshelf, and add, move or remove books on it when you ask. It only ever reads or changes the bookshelf of the account you are logged in to.',
          'To show your listings to buyers and deliver messages. Fair-price suggestions are worked out only from other BookWorm listings.',
          'To keep the service safe, including handling reports and moderating content.',
        ]} />
        <p>We do not sell your personal data, show advertising, or use analytics or advertising trackers.</p>
      </LegalSection>

      <LegalSection title="What other people can see">
        <p>Your listings and their photos, your reviews, your display name, and your city if you choose to show it are public. Your email address, bookshelf and assistant conversations are never shown to other users. Reading patterns across all accounts can shape the recommendations other readers see, but they never show which books any particular person has read.</p>
      </LegalSection>

      <LegalSection title="Services that process data for us">
        <Bullets items={[
          'Vercel hosts the website, and Neon hosts the database.',
          'Cloudinary may store uploaded photos; otherwise they are kept in our database.',
          'Groq processes your assistant messages, recent conversation and, when your question is about it, a summary of your bookshelf, to write replies.',
          'Google Books and Open Library receive book search terms, without your account details. Book cover images are fetched through our server, so those services don’t see your device’s address when you browse.',
          'Our email provider delivers one-time codes. Google handles sign-in if you choose it.',
        ]} />
        <p>BookWorm does not connect to any outside shop or marketplace. An earlier, optional eBay connection has been removed; any authorisation saved by it is no longer used and is deleted together with your account.</p>
      </LegalSection>

      <LegalSection title="Cookies">
        <p>We use one essential cookie to keep you logged in. It lasts up to 7 days and cannot be read by scripts on the page. We use no advertising or analytics cookies.</p>
      </LegalSection>

      <LegalSection title="How long we keep it">
        <p>We keep your data until you delete it or close your account. One-time codes expire after 10 minutes.</p>
      </LegalSection>

      <LegalSection title="Your choices">
        <p>From <Link to="/settings" className="link">Profile & settings</Link> you can:</p>
        <Bullets items={[
          'Change your profile details, or hide your city and turn off buyer messages.',
          'Reset learned preferences, or delete your reading history and assistant chats.',
          'Sign out of every device.',
          'Delete your account, which permanently removes your listings and photos, reviews, bookshelf, plans, conversations and messages. Reports you filed are kept without your name.',
        ]} />
      </LegalSection>

      <LegalSection title="Questions and complaints">
        <p>Grievance officer: <LegalValue value={LEGAL.grievanceOfficer} label="the grievance officer’s name" />, <LegalValue value={LEGAL.grievanceEmail} label="the grievance officer’s email address" mail />.</p>
        <p>Postal address: <LegalValue value={LEGAL.postalAddress} label="a postal address" />.</p>
      </LegalSection>

      <LegalSection title="Changes to this policy">
        <p>If this policy changes, we will update this page and the date at the top.</p>
      </LegalSection>
    </LegalPage>
  )
}
