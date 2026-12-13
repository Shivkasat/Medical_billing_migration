import { DialogProvider } from './dialog'
import { Faq } from './components/Faq'
import { FinalCta } from './components/FinalCta'
import { Footer } from './components/Footer'
import { Nav } from './components/Nav'
import { Pricing } from './components/Pricing'
import { ProductHero, ProductScreens, ProductWalkthrough } from './components/ProductTour'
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
        <ProductHero />
        <ProductWalkthrough />
        <ProductScreens />
        <Why />
        <Pricing />
        <Faq />
        <FinalCta />
      </main>
      <Footer />
    </DialogProvider>
  )
}
