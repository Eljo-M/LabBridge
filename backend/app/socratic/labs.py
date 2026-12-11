"""STEM lab rubrics for Stony Brook ESE 123 and introductory C/Python debugging labs.

Each lab defines ordered RubricSteps with:
- Conceptual keywords that indicate student mastery of the current checkpoint.
- Deterministic Level 1 (conceptual nudge), Level 2 (diagnostic question), and
  Level 3 (targeted worked analogy using DIFFERENT numbers so answers are never leaked).
- Forbidden exact-answer patterns checked by SocraticGuardrail.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.models import LabDetail, LabStepPublic, LabSummary


@dataclass(frozen=True)
class RubricStep:
    """Single step in a Socratic lab rubric."""

    step_id: str
    title: str
    objective: str
    concept_tags: tuple[str, ...]
    mastery_keywords: tuple[str, ...]
    min_keyword_matches: int
    hint_level_1: str  # Conceptual nudge
    hint_level_2: str  # Diagnostic question
    hint_level_3: str  # Targeted worked analogy (distinct numbers!)
    forbidden_answer_patterns: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class LabModule:
    """Complete internal specification for a STEM lab module."""

    lab_id: str
    course: str
    title: str
    domain: Literal["circuits", "c_programming", "python_programming"]
    difficulty: Literal["intro", "intermediate"]
    estimated_minutes: int
    accessibility_notes: str
    problem_statement: str
    given_parameters: dict[str, str]
    steps: tuple[RubricStep, ...]
    global_forbidden_patterns: tuple[str, ...] = field(default_factory=tuple)

    def to_summary(self) -> LabSummary:
        return LabSummary(
            lab_id=self.lab_id,
            course=self.course,
            title=self.title,
            domain=self.domain,
            difficulty=self.difficulty,
            step_count=len(self.steps),
            estimated_minutes=self.estimated_minutes,
            accessibility_notes=self.accessibility_notes,
        )

    def to_detail(self) -> LabDetail:
        return LabDetail(
            lab_id=self.lab_id,
            course=self.course,
            title=self.title,
            domain=self.domain,
            difficulty=self.difficulty,
            step_count=len(self.steps),
            estimated_minutes=self.estimated_minutes,
            accessibility_notes=self.accessibility_notes,
            problem_statement=self.problem_statement,
            given_parameters=self.given_parameters,
            steps=[
                LabStepPublic(
                    step_id=s.step_id,
                    title=s.title,
                    objective=s.objective,
                    concept_tags=list(s.concept_tags),
                )
                for s in self.steps
            ],
        )


LAB_CATALOG: dict[str, LabModule] = {
    "ese123_ohms_divider": LabModule(
        lab_id="ese123_ohms_divider",
        course="ESE 123",
        title="Ohm's Law & Loaded Voltage Divider Breadboard Lab",
        domain="circuits",
        difficulty="intro",
        estimated_minutes=25,
        accessibility_notes="All schematic nodes are verbally indexed (Node A = +9V rail, Node B = divider midpoint, Node G = ground).",
        problem_statement=(
            "You built a series voltage divider on a breadboard powered by Vs = 9V with "
            "R1 = 10k ohm (Node A to Node B) and R2 = 5k ohm (Node B to Ground). "
            "Determine the total series resistance, branch current, and open-circuit output voltage at Node B."
        ),
        given_parameters={"Vs": "9V", "R1": "10k ohm", "R2": "5k ohm"},
        global_forbidden_patterns=(
            r"\b15\s*k(?:ohm|Ω)?\b",
            r"\b0\.6\s*m[aA]\b",
            r"\b600\s*[uµ][aA]\b",
            r"\b3(?:\.0+)?\s*[vV]\b",
            r"\bvout\s*=\s*3\b",
        ),
        steps=(
            RubricStep(
                step_id="divider_r_total",
                title="Identify Series Equivalent Resistance",
                objective="Determine how R1 and R2 combine when no load is attached to Node B.",
                concept_tags=("series-resistance", "topology"),
                mastery_keywords=("series", "add", "sum", "r1 + r2", "r1+r2", "same current"),
                min_keyword_matches=2,
                hint_level_1=(
                    "Trace the path current takes from the positive rail through R1 and R2 to ground. "
                    "When there is no load at Node B, does the current have any other branch to split into?"
                ),
                hint_level_2=(
                    "Since every electron leaving R1 must pass straight through R2, are those two resistors "
                    "in series or in parallel, and what operation combines their resistances?"
                ),
                hint_level_3=(
                    "Analogy with different parts: imagine a 2k ohm resistor followed directly by a 6k ohm resistor "
                    "on a single wire. Because the same current flows through both, their total resistance is simply "
                    "their sum (2k + 6k = 8k ohm). How does that same rule apply to your R1 and R2?"
                ),
                forbidden_answer_patterns=(r"\b15\s*k", r"\b15000\b"),
            ),
            RubricStep(
                step_id="divider_current",
                title="Apply Ohm's Law for Series Current",
                objective="Relate source voltage Vs and total series resistance to find branch current.",
                concept_tags=("ohms-law", "current"),
                mastery_keywords=("v/r", "vs/rtotal", "divide", "voltage divided by", "ohm"),
                min_keyword_matches=2,
                hint_level_1=(
                    "Now that you know how to combine R1 and R2 into one equivalent resistance, "
                    "recall Ohm's Law linking voltage, current, and resistance."
                ),
                hint_level_2=(
                    "In V = I * R, you know the total supply voltage and the total resistance. "
                    "Which quantity goes in the numerator when solving for current I?"
                ),
                hint_level_3=(
                    "Analogy with different numbers: if a 12V battery drives an 8k ohm total series path, "
                    "you divide voltage by resistance (12V / 8k ohm = 1.5 mA). Set up that same ratio with your Vs and R_total."
                ),
                forbidden_answer_patterns=(r"\b0\.6\s*m[aA]\b", r"\b600\s*[uµ][aA]\b"),
            ),
            RubricStep(
                step_id="divider_vout",
                title="Compute Midpoint Voltage Vout",
                objective="Find the voltage drop across R2 at Node B using Ohm's Law or the voltage divider ratio.",
                concept_tags=("voltage-divider", "kvl"),
                mastery_keywords=("r2", "multiply", "ratio", "proportion", "i * r2", "r2/(r1+r2)"),
                min_keyword_matches=2,
                hint_level_1=(
                    "Node B sits directly above R2 and ground. Think about how the supply voltage "
                    "splits proportionally across series resistors."
                ),
                hint_level_2=(
                    "Which resistor's voltage drop equals Vout relative to ground, and how do you compute "
                    "a resistor's voltage drop once you know the current through it?"
                ),
                hint_level_3=(
                    "Analogy with different numbers: with a 12V source across 2k ohm (top) and 6k ohm (bottom), "
                    "the bottom resistor holds 6k / (2k + 6k) = 3/4 of the voltage, giving 9V. Apply that same "
                    "fraction idea to your R2 over total resistance."
                ),
                forbidden_answer_patterns=(r"\b3(?:\.0+)?\s*[vV]\b", r"\bthree\s+volts\b"),
            ),
        ),
    ),
    "ese123_kirchhoff_mesh": LabModule(
        lab_id="ese123_kirchhoff_mesh",
        course="ESE 123",
        title="Kirchhoff's Voltage & Current Law Two-Loop Analysis",
        domain="circuits",
        difficulty="intermediate",
        estimated_minutes=30,
        accessibility_notes="Mesh 1 runs clockwise through Vs=12V, R1=4k, and shared R3=2k. Mesh 2 runs clockwise through R3=2k and R2=6k.",
        problem_statement=(
            "Analyze a two-loop resistive network with a 12V source in Mesh 1, R1 = 4k ohm, "
            "shared center branch R3 = 2k ohm, and R2 = 6k ohm in Mesh 2. Formulate KVL/KCL equations "
            "to find the node voltage above R3."
        ),
        given_parameters={"Vs": "12V", "R1": "4k ohm", "R2": "6k ohm", "R3_shared": "2k ohm"},
        global_forbidden_patterns=(
            r"\b3\.27\s*[vV]\b",
            r"\b2\.18\s*m[aA]\b",
            r"\b1\.64\s*m[aA]\b",
        ),
        steps=(
            RubricStep(
                step_id="kvl_sign_convention",
                title="Establish KVL Loop Polarities",
                objective="Apply passive sign convention around Mesh 1 and Mesh 2.",
                concept_tags=("kvl", "passive-sign-convention"),
                mastery_keywords=("sum", "zero", "drop", "rise", "loop", "polarity"),
                min_keyword_matches=2,
                hint_level_1=(
                    "Kirchhoff's Voltage Law tracks energy conservation around any closed loop. "
                    "What must the sum of voltage rises and drops equal when you return to your starting node?"
                ),
                hint_level_2=(
                    "As you walk clockwise around Mesh 1, the 12V source is a voltage rise while R1 and R3 "
                    "are drops. How does Mesh 2's current affect the net current through the shared resistor R3?"
                ),
                hint_level_3=(
                    "Analogy with different numbers: if Loop A carries I_a clockwise and Loop B carries I_b clockwise "
                    "across a shared 1k ohm center resistor, the downward current is (I_a - I_b), so the drop in Loop A "
                    "is 1k * (I_a - I_b). Write the analogous term for your shared R3."
                ),
            ),
            RubricStep(
                step_id="kcl_node_balance",
                title="Write KCL at the Shared Top Node",
                objective="Express current conservation at the junction joining R1, R2, and R3.",
                concept_tags=("kcl", "nodal-analysis"),
                mastery_keywords=("enter", "leave", "node", "current", "equal", "sum"),
                min_keyword_matches=2,
                hint_level_1=(
                    "Focus on the junction where R1, R2, and R3 meet. Charge cannot pile up at a single wire node."
                ),
                hint_level_2=(
                    "If current enters the junction from R1 and splits into R3 and R2, what equation relates "
                    "those three branch currents using the unknown node voltage V_node?"
                ),
                hint_level_3=(
                    "Analogy with different numbers: at a junction fed by a 10V source through 5k ohm and draining "
                    "through two 10k ohm paths to ground, KCL says (10 - Vn)/5k = Vn/10k + Vn/10k. Set up that same "
                    "current balance for your circuit."
                ),
            ),
        ),
    ),
    "ese123_rc_transient": LabModule(
        lab_id="ese123_rc_transient",
        course="ESE 123",
        title="First-Order RC Transient & Time Constant Oscilloscope Lab",
        domain="circuits",
        difficulty="intermediate",
        estimated_minutes=30,
        accessibility_notes="Oscilloscope Ch1 monitors the 5V step input; Ch2 monitors capacitor voltage Vc(t).",
        problem_statement=(
            "A discharged capacitor C = 100uF is connected in series with R = 4.7k ohm to a 5V step source. "
            "Determine the time constant tau, the charging curve behavior at t = tau, and steady-state behavior."
        ),
        given_parameters={"Vstep": "5V", "R": "4.7k ohm", "C": "100uF"},
        global_forbidden_patterns=(
            r"\b0\.47\s*s\b",
            r"\b470\s*ms\b",
            r"\b3\.16\s*[vV]\b",
        ),
        steps=(
            RubricStep(
                step_id="rc_tau_formula",
                title="Compute Time Constant Tau",
                objective="Combine R and C with consistent SI units to define tau.",
                concept_tags=("rc-circuit", "time-constant", "units"),
                mastery_keywords=("r * c", "rc", "multiply", "seconds", "units", "farad"),
                min_keyword_matches=2,
                hint_level_1=(
                    "How do resistance and capacitance together govern how slowly a capacitor charges?"
                ),
                hint_level_2=(
                    "Before multiplying R and C, what powers of ten do 'kilo' (k) and 'micro' (u) represent "
                    "in standard SI units of ohms and farads?"
                ),
                hint_level_3=(
                    "Analogy with different numbers: for R = 2k ohm (2e3) and C = 50uF (50e-6), multiplying gives "
                    "tau = 2e3 * 50e-6 = 0.1 seconds (100 ms). Apply that exact unit conversion to your R and C."
                ),
                forbidden_answer_patterns=(r"\b0\.47\b", r"\b470\s*ms\b"),
            ),
            RubricStep(
                step_id="rc_charging_curve",
                title="Interpret Voltage at One Time Constant",
                objective="Understand the exponential approach to 5V at t = tau and steady state.",
                concept_tags=("exponential", "transient"),
                mastery_keywords=("63", "exponential", "1 - e", "steady", "open circuit"),
                min_keyword_matches=1,
                hint_level_1=(
                    "Capacitor charging is not linear—it starts fast and slows as Vc approaches the supply rail."
                ),
                hint_level_2=(
                    "In Vc(t) = Vstep * (1 - e^(-t/tau)), what fraction of the final voltage is reached "
                    "when t equals one time constant tau?"
                ),
                hint_level_3=(
                    "Analogy with different numbers: for a 10V step, at t = tau the factor (1 - e^-1) is roughly 0.632, "
                    "so the capacitor reaches about 6.32V. Use that same percentage to predict your 5V step."
                ),
                forbidden_answer_patterns=(r"\b3\.16\s*[vV]\b",),
            ),
        ),
    ),
    "c_pointer_segfault": LabModule(
        lab_id="c_pointer_segfault",
        course="ESE 124",
        title="C Pointer & Off-By-One Array Bounds Debugging Lab",
        domain="c_programming",
        difficulty="intro",
        estimated_minutes=20,
        accessibility_notes="Code snippets are read line-by-line with explicit line numbers and operator names.",
        problem_statement=(
            "A C function allocates `int buf[8]` and loops `for (int i = 0; i <= 8; i++) { buf[i] = i * 2; }`, "
            "causing stack corruption on the lab machine. Diagnose the loop bound and explain how pointer indexing works."
        ),
        given_parameters={"array_size": "8", "loop_header": "for (int i = 0; i <= 8; i++)"},
        global_forbidden_patterns=(
            r"for\s*\(\s*int\s+i\s*=\s*0\s*;\s*i\s*<\s*8\s*;\s*i\+\+\s*\)",
            r"change\s*<=\s*to\s*<",
        ),
        steps=(
            RubricStep(
                step_id="c_valid_indices",
                title="Identify Valid Zero-Based Indices",
                objective="Determine the valid index range for an 8-element C array.",
                concept_tags=("arrays", "zero-indexing", "bounds"),
                mastery_keywords=("0", "7", "zero", "index", "out of bounds", "eight"),
                min_keyword_matches=2,
                hint_level_1=(
                    "In C, array indexing starts at 0. Count how many elements exist from index 0 up to index 8 inclusive."
                ),
                hint_level_2=(
                    "If `buf` holds 8 integers starting at `buf[0]`, what is the index of the very last valid element, "
                    "and what happens on the iteration where `i` equals 8?"
                ),
                hint_level_3=(
                    "Analogy with a different size: an array `int a[4]` has valid slots a[0], a[1], a[2], a[3]. "
                    "Writing to a[4] steps one `sizeof(int)` past the end of the array. Compare that to `buf[8]`."
                ),
            ),
            RubricStep(
                step_id="c_fix_condition",
                title="Repair the Loop Termination Condition",
                objective="Explain what comparison operator prevents the out-of-bounds write.",
                concept_tags=("loops", "memory-safety"),
                mastery_keywords=("strictly less", "less than", "stop before", "exclude", "bound"),
                min_keyword_matches=1,
                hint_level_1=(
                    "Look closely at the comparison operator in the loop header that decides when to stop."
                ),
                hint_level_2=(
                    "Right now the loop continues while `i` is less than OR equal to the array length. "
                    "How should that condition behave when `i` reaches the length?"
                ),
                hint_level_3=(
                    "Analogy: for an array of size N = 4, you want the loop to run for 0, 1, 2, 3 and stop the moment "
                    "the counter equals N. Which comparison operator stops right before N?"
                ),
            ),
        ),
    ),
    "python_recursion_bug": LabModule(
        lab_id="python_recursion_bug",
        course="CSE 101 / ESE 124",
        title="Python Recursion Base Case & Mutable Default Debugging Lab",
        domain="python_programming",
        difficulty="intro",
        estimated_minutes=20,
        accessibility_notes="Trace frames are read in call-stack order from outer call to inner base case.",
        problem_statement=(
            "A student wrote `def collect_evens(n, acc=[]):` without a proper base case for `n < 0`, "
            "causing both RecursionError and shared list state across calls. Identify both defects."
        ),
        given_parameters={"signature": "def collect_evens(n, acc=[])", "symptom": "RecursionError & shared list"},
        global_forbidden_patterns=(
            r"def\s+collect_evens\s*\(\s*n\s*,\s*acc\s*=\s*None\s*\)",
            r"if\s+acc\s+is\s+None\s*:\s*acc\s*=\s*\[\]",
        ),
        steps=(
            RubricStep(
                step_id="py_base_case",
                title="Diagnose Missing Base Case",
                objective="Explain why recursion never terminates for negative or zero inputs.",
                concept_tags=("recursion", "base-case", "stack-overflow"),
                mastery_keywords=("base case", "terminate", "stop", "zero", "negative", "return"),
                min_keyword_matches=2,
                hint_level_1=(
                    "Every recursive function needs a stopping condition that returns without calling itself again."
                ),
                hint_level_2=(
                    "Trace what happens when `n` reaches 0 and the function calls itself with `n - 1`. "
                    "Does anything stop `n` from becoming -1, -2, -3 forever?"
                ),
                hint_level_3=(
                    "Analogy: in a recursive countdown `countdown(k)`, you must stop and return when `k <= 0` "
                    "before making the recursive call. What stopping condition does `collect_evens` need?"
                ),
            ),
            RubricStep(
                step_id="py_mutable_default",
                title="Diagnose Mutable Default Argument",
                objective="Explain why `acc=[]` leaks values between separate function calls.",
                concept_tags=("mutable-default", "python-scoping"),
                mastery_keywords=("default", "shared", "evaluated once", "none", "mutable", "new list"),
                min_keyword_matches=2,
                hint_level_1=(
                    "In Python, when is a default parameter expression like `acc=[]` actually created in memory?"
                ),
                hint_level_2=(
                    "If the empty list is created once at function definition time rather than on each call, "
                    "what happens the second time you call the function without passing `acc`?"
                ),
                hint_level_3=(
                    "Analogy: using a sentinel like `None` as the default parameter lets you allocate a fresh list "
                    "inside the function body whenever the caller omits it. Why does that prevent cross-call leakage?"
                ),
            ),
        ),
    ),
}


def list_lab_summaries() -> list[LabSummary]:
    """Return all available STEM lab summaries."""
    return [lab.to_summary() for lab in LAB_CATALOG.values()]


def get_lab(lab_id: str) -> LabModule | None:
    """Lookup a lab module by ID."""
    return LAB_CATALOG.get(lab_id)
