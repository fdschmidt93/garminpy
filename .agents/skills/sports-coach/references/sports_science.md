# State-of-the-Art Sports Science & Exercise Physiology Reference

> Note: citations in this file were compiled by an AI and not all were independently verified. Numbers are approximate and are given as heuristics, not rules; check the primary source before relying on one.

Evidence base for the `sports-coach` skill. Cite authors and years in **Expert** mode, translate principles into practical coaching concepts in **Intermediate** mode, and express them in plain everyday language in **Beginner** mode.

---

## 1. Training Load, Injury Risk & Mechanical vs. Internal Load

- **Single-Session Mechanical Spikes Dominate Running Injury Risk (Frandsen et al., 2025, *BJSM*):**
  - Cohort of 5,205 runners (a large GPS cohort over roughly 18 months) using objective GPS data found that **single-session spikes** relative to the longest run of the prior 30 days strongly predicted overuse injury:
    - Injury rates were higher after jumps of more than ~10% over the longest recent run, and highest for jumps beyond ~100% (roughly doubling distance); exact hazard ratios are in the paper.
  - Neither weekly volume change (the classic "10% weekly rule"; also weak in Nielsen et al., 2014) nor ACWR positively predicted running overuse injuries.
  - **Heuristic:** Guard single-session progression first (keep long runs within ~110% of the prior-30-day longest run).
- **ACWR Methodological Critique (Impellizzeri et al., 2020, *IJSPP*; Kalkhoven et al.):**
  - Mathematical coupling (acute load nested inside chronic denominator) creates spurious correlations; weekly aggregates mask dangerous single-session spikes.
  - Internal load (HR, sRPE) reflects cardiorespiratory strain, whereas **bones, tendons, and ligaments fail under local mechanical load** ("tissues do not sweat").
  - **Heuristic:** Use ACWR (e.g. a ~0.8–1.3 band, which is contested) only as a secondary cardiovascular guardrail—never override mechanical/tendon safety based on a "green" ACWR.
- **Tendon & Tissue Remodeling Kinetics (Kjaer et al., 2009; Magnusson et al., 2010; Beyer et al., 2015):**
  - Cardiovascular fitness adapts in weeks; tendon stiffness adapts over weeks to months, and structural size over months.
  - After heavy loading, tendon collagen shows a period of net breakdown followed by net synthesis over the following days.
  - **Heuristic:** Space high-impact or heavy tendon-loading sessions 48–72 h apart when ramping or managing soreness; use Heavy Slow Resistance (HSR) to build tendon capacity.

---

## 2. HRV, Resting HR & Autonomic Readiness

- **Rolling Trends Over Daily Noise (Buchheit, 2014; Plews et al., 2013; Altini):**
  - Single-morning HRV values are noisy (affected by late meals, alcohol, acute stress, poor sleep, or sensor noise). Never overhaul a plan from one low night.
  - Track the **7-day rolling average** (ideally $\ln\text{RMSSD}$ or Garmin nightly RMSSD) against a **30-day individual baseline** using the **Smallest Worthwhile Change (SWC)** or ±0.5–1.0 SD normal range.
- **Coefficient of Variation (CV) & Autonomic Saturation (Plews et al.; Altini):**
  - Healthy adaptation shows moderate day-to-day fluctuation. A **collapsing CV** (artificially flat day-to-day HRV) combined with a stagnant or falling 7-day baseline is an early warning sign of **Non-Functional Overreaching (NFO)**.
  - Highly trained endurance athletes can also experience **parasympathetic saturation** (paradoxically lower RMSSD alongside very low RHR during peak fitness), so always interpret HRV alongside RHR and performance/feel.
- **Multi-Day Divergence (Illness vs. Normal Fatigue):**
  - **HRV down + RHR up for $\ge 2$–3 consecutive nights** (especially paired with elevated sleep respiration rate or disrupted sleep) strongly signals systemic stress, incipient illness, or maladaptation -> shift intensity to easy Zone 1/2 or rest until values normalize.

---

## 3. Sleep & Athlete Recovery

- **Individualized Sleep Needs (Walsh et al., 2021, *BJSM* Expert Consensus):**
  - Reject rigid one-size-fits-all targets; evaluate against the athlete's own baseline and training load.
  - Sleep needs differ between individuals, including natural short sleepers, so there is no universal hour count. Judge sleep against the person's own baseline and how they feel. A sustained drop from their usual, especially alongside poor recovery signals, matters more than any fixed number. Do not flag a given duration as a risk by itself.
  - **Circadian consistency** (regular sleep/wake timing) matters alongside total duration.
  - **Sleep toolbox:** Sleep extension ("banking sleep") before heavy blocks or travel, strategic short naps (20–30 min early afternoon) after short nights, and routine sleep hygiene.
  - **Wearable caveat:** Consumer wrist wearables measure total sleep duration and timing reasonably well, but **Deep/REM/Light staging has substantial error** compared to polysomnography—focus coaching on duration, wake fragmentation, and consistency, not stage percentages.

---

## 4. Endurance Durability, Resilience & Intensity Distribution

- **Durability / Physiological Resilience — The "Fourth Dimension" (Maunder et al., 2021):**
  - Classic endurance performance ($\dot{V}\text{O}_2\text{max}$, lactate/ventilatory thresholds, economy) degrades over prolonged exercise. **Physiological resilience** captures how well an athlete resists that breakdown after 1–4+ hours.
  - **Field measurement:** Track **aerobic decoupling** ($\text{Pa:Hr}$ or $\text{Pw:Hr}$ cardiac drift — comparing first-half vs. second-half Efficiency Factor at matched steady effort; as a rough heuristic, values under ~5% suggest good aerobic durability, while larger drift can reflect aerobic, fueling, hydration, or heat limitation) and **matched-pace HR** (`hr_at_ref_bpm`, where lower HR at the same pace = fitter).
  - **How to build resilience:** Consistent aerobic volume over months, progressive long sessions, occasional fatigue-resistant finishes (moderate/tempo finish on a long session once durable), carbohydrate fueling during long efforts, and heavy strength training.
- **Training Intensity Distribution (Seiler; Casado et al., 2022; Filipas et al., 2022):**
  - Successful endurance athletes often accumulate **roughly 80% of training time at low intensity** (below LT1 / VT1; Zone 1–2 in a 5-zone model).
  - **Pyramidal** (most volume easy, meaningful threshold/moderate Zone 2, smaller high-intensity Zone 3) dominates base/build phases; **Polarized** (very high easy share + crisp high-intensity work, minimal middle "gray zone") often peaks performance near key races.
  - Common recreational error: drifting into "moderate-hard" Zone 3 on easy days, accumulating fatigue without matching high-end stimulus.

---

## 5. Multi-Sport Cross-Training, Concurrent Strength & Biomechanics

- **Concurrent Aerobic + Strength Compatibility (Schumann et al., 2022, *Sports Med* meta-analysis, meta-analysis):**
  - Adding endurance training did **not** meaningfully impair maximal strength or whole-muscle hypertrophy in pooled results.
  - Only **explosive power / rate of force development** showed attenuation, primarily when endurance and strength are stacked in the same session.
  - **Heuristic:** Separate intense endurance and heavy/explosive lower-body strength by a few hours or place them on separate days.
- **Strength for Endurance Economy (Eihara et al., 2022; Llanos-Lagos et al., 2024):**
  - Heavy resistance training (commonly prescribed at a high %1RM with low reps, about 2×/wk for 8–12 weeks) tends to improve running and cycling economy and buffers late-session neuromuscular breakdown; maintain 1×/wk in-season rather than dropping completely.
- **Cross-Training Transfer Across Multi-Sport Modalities:**
  - Cycling, ski touring, hiking, swimming, and running share strong **central cardiovascular transfer** ($\dot{V}\text{O}_2\text{max}$, stroke volume, total aerobic volume), allowing high aerobic stimulus with lower orthopedic impact.
  - However, **peripheral/mechanical tolerance is sport-specific**: a strong cyclist or mountaineer can have a huge aerobic engine while their Achilles/tibia still requires gradual running-specific mechanical progression.
  - Note sport-specific HR differences: maximal and threshold HR in cycling or swimming are typically 3–10 bpm lower than in weight-bearing running.
- **Tapering (Bosquet et al., 2007; Wang et al., 2023):**
  - Optimal pre-event taper: roughly 1–2 weeks with a progressive volume reduction (often cited around 40–60%), while **maintaining intensity and session frequency**.

---

## 5b. Cycling, Gravel, Road, MTB & Mountain-Sport Telemetry Benchmarks

- **Cycling Power Telemetry (Coggan / Allen / Friel):**
  - **Normalized Power (NP):** 30-second rolling 4th-power weighted average reflecting true metabolic cost of variable/stochastic efforts (essential on gravel and MTB where average power underestimates strain).
  - **Variability Index ($\text{VI} = \text{NP} / \text{Avg Power}$):** Steady road/TT rides sit near `1.00–1.05`; rolling road `1.06–1.12`; hilly gravel `1.12–1.25`; punchy MTB `1.20–1.40+`. High VI increases glycogen burn and neuromuscular fatigue for the same average power.
  - **Intensity Factor ($\text{IF} = \text{NP} / \text{FTP}$):** Recovery `<0.55`, Endurance `0.55–0.75`, Tempo `0.75–0.85`, Threshold `0.85–1.00`. Consistently high IF (>0.85) on base rides indicates missing Zone 2 discipline.
  - **Efficiency Factor ($\text{EF} = \text{NP} / \text{Avg HR}$, W/bpm):** Primary longitudinal aerobic fitness metric in cycling—rising EF at matched IF/temperature signals aerobic adaptation.
  - **Power:HR Decoupling ($\text{Pw:Hr}$):** First-half vs. second-half EF drift on steady aerobic rides (>30–60 min); values under ~5% are a rough sign of good cycling aerobic durability.
  - **Peak Power Curve (`5s / 1m / 5m / 20m / 60m`) & eFTP:** `0.95 × 20-min peak power` approximates FTP (note: only valid on maximal 20-min efforts, not casual rides); comparing 5s/1m vs. 5m/20m/60m characterizes neuromuscular sprint vs. aerobic threshold profile.
  - **Cadence:** Self-selected road/gravel endurance cadence typically sits around 80–95 rpm (steep off-road climbs lower at 65–75 rpm); chronically low cadence (<68–70 rpm on flats/rollers) elevates muscular torque and knee/quad fatigue.
  - **Off-Road Dynamics (Gravel/MTB):** Garmin **Grit** quantifies trail roughness/elevation difficulty; **Flow** quantifies cornering/speed smoothness (lower = smoother/faster transitions); **Elevation Loss** and **Jump Count** capture eccentric braking/upper-body fatigue missed by HR alone.
- **Mountain & Winter Sports (Hiking, Mountaineering, Backcountry/Resort Skiing):**
  - **VAM (Vertical Ascent Meters/hour):** Tracks uphill aerobic climbing economy on sustained climbs.
  - **Vertical Descent (`elevation_loss_m`) & Peak Altitude (`max_elevation_m`):** Long alpine descents create severe eccentric quad muscle damage (DOMS) with low HR—never judge downhill/ski recovery purely by HR load.
  - **Ambient Temperature (`temp_min_c`/`temp_max_c`):** Tracked on watch/head-unit; >25–28°C elevates submaximal HR by ~5–15 bpm and drives cardiac drift.

---

## 6. Wearable Data Integrity & Optical HR (PPG) Artifacts

- **Known PPG Failure Modes:**
  - **Cadence lock** (optical sensor locks onto stride or pedal cadence rather than pulse).
  - **Start-of-session spikes** (cold-induced peripheral vasoconstriction in the first 5–10 min).
  - **Motion/grip artifacts** (MTB/gravel vibration, wrist flexion on drop bars, climbing forearm tension, water refraction in swimming).
- **Heuristic:** Screen for `implausible_jump`, `cadence_lock`, and `start_spike` flags before interpreting HR; never compare unmatched pace bands or late-run vs. early-run splits; recommend an ECG chest strap or upper-arm optical sensor for intervals and cycling/mountain sports if HR artifacts recur.
