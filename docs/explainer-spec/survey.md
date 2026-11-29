# Survey: 25 PhET + 15 myPhysicsLab simulations

Done 2026-11-29 to find the common structure behind interactive explainers, as the basis for `ExplainerSpec`
(see `explainer-spec.schema.json` and `docs/superpowers/specs/2026-11-29-explainer-spec-design.md`).

## Method

- **PhET** (github.com/phetsims): PhET moved to a private monorepo in 2026 and the last commit of every public repo
  deletes the code ("Sunset polyrepo"). We read each repo at the commit **before** the sunset: model classes,
  `NumberProperty` / `EnumerationProperty` declarations with their `range` and `units`, `step()` methods, screens —
  plus each repo's `doc/model.md` (the model description PhET writes for teachers).
  Coverage: 21 with model code, 3 thin wrappers around shared code (concentration, diffusion,
  circuit-construction-kit-dc), 1 description only (gas-properties).
- **myPhysicsLab** (github.com/myphysicslab, Apache 2.0): each sim's `*Sim.ts` declares its variables and parameters
  as named strings (`static readonly en`) and implements one shared interface (`AbstractODESim`: a `VarsList` of
  state, named `ParameterNumber`s, `evaluate()` for the rates, events/collisions, `modifyObjects()` to sync visuals).

## PhET (25)

| # | Sim | Domain | Objects (main) | User controls (with ranges/units) | Update rule | Presets / extras |
|---|---|---|---|---|---|---|
| 1 | projectile-motion | physics | cannon, projectile, target | angle, speed, mass (kg), diameter (m), drag coeff., gravity (m/s²), altitude (m) | ODE with drag + landing event | object types (cannonball, piano, car…); stats screen |
| 2 | pendulum-lab | physics | pendulum ×2, ruler, stopwatch, period timer | length, mass, gravity, friction | ODE | planets (gravity); energy screen |
| 3 | masses-and-springs | physics | springs, masses, ruler | mass, spring constant, damping, gravity (m/s²) | ODE | vectors: velocity/acceleration/gravity/spring |
| 4 | energy-skate-park | physics | skater, track (control points) | mass, friction, gravity | ODE along a path | scenes; KE/PE/thermal plots, pie and bar charts |
| 5 | forces-and-motion-basics | physics | cart, pullers, items | applied force [−500..500], mass [1..200], friction | ODE (net force) | sum-of-forces / speed toggles |
| 6 | gravity-and-orbits | physics | bodies (sun, earth, moon, satellite) | masses, gravity on/off | n-body ODE | scenes; path, velocity, measuring tape |
| 7 | wave-on-a-string | physics | string, oscillator, clamp | amplitude, frequency [0..3], damping [0..1], tension, pulse width | wave (PDE) | modes manual/oscillate/pulse; end fixed/loose/none |
| 8 | bending-light | physics | laser, media, prisms, probes | wavelength, index of refraction, angle | law (Snell) | media air/water/glass/diamond/mystery |
| 9 | circuit-construction-kit-dc | physics | wires, batteries, resistors, bulbs | resistance, voltage | network solve | (wrapper; code in shared repo) |
| 10 | faradays-electromagnetic-lab | physics | magnet, coils, compass, bulb, voltmeter | strength %, loops, AC frequency %, voltage (V) | fields + derived (flux, EMF) + rotor ODE | 5 screens (bar magnet → transformer) |
| 11 | gas-properties | physics | particles, container, thermometer, pressure gauge | number, temperature, volume, heat | particles (kinetic) | description only |
| 12 | states-of-matter | physics/chem | atoms/molecules, container | heat/cool [−1..1], atom diameter (pm), interaction strength | particles (molecular dynamics) | phase screens; thermostat |
| 13 | reactants-products-and-leftovers | chemistry | reactants, products, leftovers | coefficients, quantities | stoichiometry (counts) | sandwiches analogy; game |
| 14 | balancing-chemical-equations | chemistry | equation terms, atom counts | coefficients | atom balance constraint | ~30 molecules (H2O, CO2, CH4…); game |
| 15 | molecule-shapes | chemistry | central atom, bonds, lone pairs | add/remove pair groups (0..6) | law (VSEPR geometry) | real molecules screen |
| 16 | ph-scale | chemistry | beaker, solution, dropper, faucets, pH meter | volumes (L), flow rates (L/s) | law + mixing flows | solutions (battery acid, coffee, milk, blood…) |
| 17 | build-an-atom | chemistry | protons, neutrons, electrons | counts | law (element, charge, mass number) | game |
| 18 | concentration | chemistry | beaker, shaker, dropper, evaporator | solute amount (mol), volume (L), evaporation (L/s) | flows + saturation event | solutes list (via beers-law-lab code) |
| 19 | beers-law-lab | chemistry | light, cuvette, detector | concentration (mol/L), wavelength, path length | law (A = εbc) | solutes; transmittance/absorbance |
| 20 | gene-expression-essentials | biology | DNA, genes, polymerase, mRNA, ribosomes, transcription factors | TF level, affinities [0..1], degradation rates | **state machines** + agents | 3 screens; simplifications listed in model.md |
| 21 | natural-selection | biology | bunnies, wolves, food, environment | mutations (fur/ears/teeth), dominance, selection agents | **population / agents**, clock in generations | environment equator/arctic; Punnett, proportions |
| 22 | neuron | biology | axon membrane, Na⁺/K⁺ ions, gated and leak channels | stimulus, show charges/concentrations | ODE (Hodgkin-Huxley) + particle illustration | "no ion pump: beyond scope" |
| 23 | membrane-transport | biology | membrane, channels (leak, ligand-, voltage-gated), Na/K pump, Na-glucose cotransporter, ligands, solutes | solute amounts inside/outside, channel types | **compartments + transport** (passive/facilitated/active), random walk, channel states | 5 screens; membrane potential (mV) |
| 24 | greenhouse-effect | earth | sun, photons, atmosphere layers, clouds, ground | GHG concentration, albedo [0..0.9], cloud on/off | energy-balance ODE + photon particles | dates (ice age, 1750, 1950, 2020); temperature units |
| 25 | diffusion | physics/chem | particles, two halves, divider | particle counts, mass, radius, temperature | particles + divider removal event | (wrapper of gas-properties code) |

## myPhysicsLab (15)

| # | Sim | State variables | Parameters | Update rule |
|---|---|---|---|---|
| 1 | Pendulum | angle, angle velocity | length, mass, gravity, damping, drive amplitude, drive frequency, limit angle | ODE (+ driven) |
| 2 | Double pendulum | angle-1/2, angle-1/2 velocity | rod-1/2 length, mass-1/2, gravity | ODE (chaos) |
| 3 | Cart + pendulum | cart position/velocity, pendulum angle/velocity | cart mass, pendulum mass/length, spring stiffness, damping ×2, gravity | ODE (coupled) |
| 4 | Single spring | position, velocity | mass, stiffness, rest length, damping | ODE |
| 5 | Double spring | positions, velocities | masses, stiffness, length, damping, third spring | ODE (coupled modes) |
| 6 | Chain of springs | x/y position and velocity per link | links, mass, stiffness, damping, gravity, anchors | ODE (many bodies) |
| 7 | Collide spring | block positions/velocities | blocks, mass, spring stiffness/length, start gap | ODE + collision events |
| 8 | Roller coaster (single) | position along path, velocity | mass, gravity, damping, (spring) | ODE along a path |
| 9 | Vibrating string | displacement field | tension, density, damping, shape, points | PDE (wave) |
| 10 | Magnet wheel | angle, angular velocity | mass, damping, magnet strength, number of magnets, angle between | ODE |
| 11 | Molecule (springs) | atom positions/velocities | damping, elasticity, gravity | ODE + wall collisions |
| 12 | Billiards | rigid bodies | formation (one hits three/six), offset, speed | rigid-body engine + collisions |
| 13 | Newton's cradle | rigid bodies | pendulums, length, radius, offset | rigid-body engine + collisions |
| 14 | Pendulum clock | rigid bodies (escapement, pendulum) | (shared rigid-body params) | rigid-body engine + contacts |
| 15 | Mutual attraction | bodies | number of bodies | n-body gravity |

## What they all share

1. **Objects** — named things, some purely instruments (rulers, stopwatches, probes, meters).
2. **Quantities** — every value is named, with a unit and a range; state (changes over time), parameter (the learner
   sets it), or derived (computed). PhET: `NumberProperty({range, units})`; myPhysicsLab: `VarsList` + `ParameterNumber`.
3. **One update rule** of only nine kinds: ODE (most of the 40), PDE/wave, rigid-body + collisions,
   particles/random motion, state machine, population/agents, stoichiometry, law-only (no time), network solve.
4. **Controls** change only named quantities (slider, toggle, select, drag).
5. **Presets** — named starting setups (planets, solutions, formations, dates, projectile objects).
6. **Views** — readouts, plots, vectors, trails, particles; play/pause/speed/reset on a clock.
7. **Declared scope** — PhET's `model.md` states what is simplified or deliberately left out ("tRNA is not
   depicted", "no ion pump: beyond scope", "rates tuned for pedagogy"). This is the main tool against
   explainers that wander off topic.

Biology and chemistry add three things the current Deep Zoom `SimSpec` (ODE only) cannot express:
**compartments with transport**, **reactions with stoichiometry**, and **state machines / ordered stages**.
