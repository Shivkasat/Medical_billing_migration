import { DialogProvider } from './dialog'
import { Connected } from './components/Connected'
import { Faq } from './components/Faq'
import { Features } from './components/Features'
import { FinalCta } from './components/FinalCta'
import { Footer } from './components/Footer'
import { Hero } from './components/Hero'
import { Nav } from './components/Nav'
import { Pricing } from './components/Pricing'
import { PurchaseFlow } from './components/PurchaseFlow'
import { Showcase } from './components/Showcase'
import { Statement } from './components/Statement'
import { Why } from './components/Why'

export default function App() {
  return (
    <DialogProvider>
      <a
        href="#features"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[200] focus:rounded-full focus:bg-forest focus:px-4 focus:py-2 focus:text-ivory"
      >
        Skip to content
      </a>
      <Nav />
      <main>
        <Hero />
        <Statement />
        <Features />
        <PurchaseFlow />
        <Showcase />
        <Connected />
        <Why />
        <Pricing />
        <Faq />
        <FinalCta />
      </main>
      <Footer />
    </DialogProvider>
  )
}
