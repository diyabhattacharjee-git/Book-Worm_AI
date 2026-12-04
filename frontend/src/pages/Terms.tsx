import { Link } from 'react-router'
import { Bullets, LegalPage, LegalSection } from '../components/LegalPage'
import { LegalValue } from '../legal'
import { LEGAL, LEGAL_UPDATED } from '../utils/legal'

export default function Terms() {
  return (
    <LegalPage title="Terms of service" updated={LEGAL_UPDATED}
      intro="These terms explain how BookWorm works and what we expect from everyone who uses it. By creating an account or using the site, you agree to them.">
      <LegalSection title="What BookWorm is">
        <p>BookWorm helps you discover books, keep a bookshelf, get recommendations and talk to a reading assistant. It also has a community marketplace where readers list their own second-hand books for other readers. BookWorm is run by <LegalValue value={LEGAL.operator} label="the operator’s name" />.</p>
      </LegalSection>

      <LegalSection title="Your account">
        <Bullets items={[
          'Give accurate details, keep your password to yourself, and tell us if you think someone else is using your account.',
          'One account per person. You are responsible for what happens under your account.',
          'You must be old enough to agree to these terms where you live, or use BookWorm with a parent’s or guardian’s permission.',
          <>You can close your account at any time from <Link to="/settings" className="link">Profile & settings</Link>.</>,
        ]} />
      </LegalSection>

      <LegalSection title="The community marketplace">
        <Bullets items={[
          'BookWorm is not the seller of any listed book. Buyers and sellers deal directly with each other.',
          'BookWorm does not process payments, hold money, arrange delivery or guarantee any sale, and does not verify every seller or listing. Take sensible care when meeting or paying someone.',
          'Sellers must own what they list, describe its condition honestly, use their own photos, and mark a book sold or inactive when it is no longer available.',
          'Do not list pirated or counterfeit copies, anything that is not a book, or anything that is illegal to sell.',
          'Price suggestions and “fair price” ranges are estimates worked out only from other BookWorm listings’ asking prices. They are not sale prices or valuations, and when there are too few comparable listings we say so rather than guess.',
        ]} />
      </LegalSection>

      <LegalSection title="What you post">
        <Bullets items={[
          'You keep ownership of your reviews, listings, photos and messages. You allow BookWorm to store and show them so the service can work.',
          'Only post content you have the right to share. No harassment, hate, spam, scams, or other people’s personal information.',
          'We may remove content or suspend accounts that break these terms, and we act on reports from other readers.',
        ]} />
      </LegalSection>

      <LegalSection title="Recommendations, search and the assistant">
        <Bullets items={[
          'Recommendations and search results are produced automatically and may not suit you; use your own judgement.',
          'The reading assistant writes replies with an AI model. Replies can be wrong or incomplete, so check anything important.',
          'The assistant only changes your bookshelf when you ask it to, and only your own bookshelf.',
          'Book details come from Open Library and Google Books and may contain errors.',
        ]} />
      </LegalSection>

      <LegalSection title="Availability and changes">
        <p>BookWorm is offered free of charge and as it is. Features may change, pause or stop. If we change these terms, we will update this page and the date at the top; continuing to use BookWorm after a change means you accept it.</p>
      </LegalSection>

      <LegalSection title="Responsibility">
        <p>To the extent the law allows, BookWorm is not responsible for transactions or disputes between buyers and sellers, for content posted by other users, or for losses caused by relying on recommendations, price estimates or assistant replies. Nothing in these terms limits rights you have under law that cannot be limited.</p>
      </LegalSection>

      <LegalSection title="Governing law">
        <p><LegalValue value={LEGAL.governingLaw} label="the governing law and courts for these terms" /></p>
      </LegalSection>

      <LegalSection title="Contact">
        <p>Questions about these terms? See the <Link to="/contact" className="link">contact page</Link>. Our <Link to="/privacy" className="link">privacy policy</Link> explains how we handle your data.</p>
      </LegalSection>
    </LegalPage>
  )
}
