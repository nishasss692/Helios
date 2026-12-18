# core/risk_scheduler  (Person A)
Link-risk fusion R = 1 - prod(1 - k_i * p_i) and the scheduler (greedy baseline first, OR-Tools optional).
Weights k_i live in a versioned config; every one is a labelled heuristic (docs/ASSUMPTIONS.md).
Same inputs + seed => identical plan. Infeasible jobs return a reason, never a silent drop.
