const statements = [
  {
    title: 'Designed around your workflow.',
    text: 'Mediverese follows how a pharmacy really runs: scan, bill, restock, reconcile. Nothing is bolted on, and nothing asks your team to work around the software.',
  },
  {
    title: 'Clarity in every transaction.',
    text: 'Every bill, batch, payment and adjustment is recorded and traceable, with an audit trail for sensitive actions and permissions for every role.',
  },
  {
    title: 'Powerful technology. Effortless experience.',
    text: 'AI reads supplier bills and automation handles reminders. The intelligence works in the background while your team looks after customers.',
  },
]

export function Why() {
  return (
    <section id="why" className="bg-paper py-24 sm:py-32">
      <div className="wrap">
        <h2 className="display text-[clamp(2.8rem,6vw,5.2rem)]">Why Mediverese.</h2>
        <div className="mt-14 sm:mt-20">
          {statements.map((item) => (
            <div key={item.title} className="grid gap-6 border-t border-ink/15 py-10 sm:py-14 lg:grid-cols-12 lg:gap-12">
              <h3 className="display text-[clamp(2.2rem,4.6vw,4rem)] lg:col-span-7">{item.title}</h3>
              <p className="max-w-[30rem] text-[17px] leading-relaxed text-muted lg:col-span-5 lg:pt-3">{item.text}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}
