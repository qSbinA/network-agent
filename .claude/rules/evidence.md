# Evidence: the standard for a diagnosis

For the main agent, the diagnostician and the verifier. Each rule here was paid for with hours of
wrong diagnosis.

## 1. Was the detector armed?
**Never conclude that something is absent unless you can show that what looks for it was on and
looking when it should have happened.** A log with no caller-ID events proves nothing if the device
never armed its caller-ID detector while the phone rang. A negative finding names the detector, the
proof that it was armed, and the event that fell inside its window. The same goes for your own
monitoring: trust an alert only after a forced failure has set it off.

## 2. Where is the healthy control?
**Every diagnosis names one.** "This port dropped 1,200 times" means little until "0 to 3 on every
other port of the same switch" stands next to it. Without a control you have a coincidence.

## 3. Traps that look like proof
- **An answered call isn't a working call path.** A gateway can answer by itself while the busy
  tone plays inside the "answered" call.
- **A 200 response isn't an applied change.** Some recorders and modems say yes and ignore the
  write. Success is a fresh read that shows the new value.
- **The start and end of a recording aren't the whole of it.** Judge the full length.
- **One clean test doesn't fix something that comes and goes.** Decide the measure first: so many
  clean samples in a row, or a rate below a limit over a set time, with the instrument running the
  whole time.
- **A probe that can't see the thing.** A camera that doesn't answer a ping from the wrong network
  isn't dead. Check that the probe finds a healthy one of the same kind.

## 4. Start outside
For anything that comes from a provider (internet, phone line, TV), check the provider's side
first: outage, plan, an add-on that isn't active, a change still being rolled out. It is cheap to
rule out and easy to forget.

## 5. Let someone attack it
Before a deep diagnosis drives a risky change, have the `verifier` go through the claims one by
one: CONFIRMED, REFUTED or UNVERIFIABLE. Skip it for small changes that are easy to undo.
