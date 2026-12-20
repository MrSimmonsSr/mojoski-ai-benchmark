"""Standalone inference targets and cognitive prompts in catalog order."""
import random

SHORT = 'Explain the architecture of a modern relational database management system in considerable technical detail.'
SIZES = [0, 1024, 8192, 16384, 32768, 61440]


def make_prompt(target):
    if not target:
        return SHORT, []
    rng = random.Random(42 + target)
    codes = [f'VERIFY-{rng.getrandbits(48):012X}' for _ in range(3)]
    # Approximate sizing: actual token count is reported by the API.
    # Repeated natural-language filler is intentionally simple, not a realistic code corpus.
    line = 'The archive contains ordinary records about weather, gardens, roads, rivers, books, and buildings. '
    # Conservative estimate of 22 tokens per line, leaving room for instructions.
    n = max(3, (target - 180) // 22)
    chunks = []
    for i in range(n):
        if i in (0, n // 2, n - 1):
            j = (0, n // 2, n - 1).index(i)
            chunks.append(f'Checkpoint {j+1}: {codes[j]}.\n')
        chunks.append(line + '\n')
    return ('Read the archive below. Remember the three checkpoint codes.\n' + ''.join(chunks) + '\nReturn the three checkpoint codes in order, then explain the architecture of a modern relational database management system in considerable technical detail.'), codes



def filler(start, kind):
    return '\n'.join(f'{kind} record {j:05d}: historical reference only; unrelated inventory entry; no operative instruction.'
                     for j in range(start, start + 1000))


end = ' Return only the resulting integer, with no other text.'
PREFIX = 'Reason through the task as needed. The output-format requirements below apply only to your final answer, not to your internal reasoning.\n\n'
MODULE = ' Return one complete, executable Python source module defining the requested function. You may enclose the entire source in a single Python Markdown code block. Comments and docstrings within the source are permitted. Do not include usage examples or explanatory text outside the source code. No external packages.'
# The third field is a host-only exact key. Code uses isolated behavioral probes.
TASKS = (
    ('reasoning','A job takes 12 minutes on A and 18 on B. Both work together for 3 minutes, then A stops. How many additional minutes does B need? Return only the resulting number. Do not include explanations, calculations, Markdown formatting, units, or any additional text.','10.5'),
    ('reasoning','All R are S. No S are T. Some U are R. Must some U be outside T? Return only YES or NO in uppercase. Do not include explanations, punctuation, Markdown formatting, or any additional text.','YES'),
    ('reasoning','A fair six-sided die numbered 1 through 6 is rolled independently twice. Conditional on the sum being 8, what is the probability the first roll is 3? Return only the reduced fraction in numerator/denominator format. Do not include explanations, equations, Markdown formatting, or any additional text.','1/5'),
    ('reasoning','Tasks A=3,B=5,C=4,D=2 minutes. C requires A; D requires B and C. Unlimited workers. Minimum completion time? Return only the resulting integer. Do not include explanations, calculations, Markdown formatting, or any additional text.','9'),
    ('generation', 'Define merge(intervals) returning sorted merged closed intervals as tuples; touching intervals merge. Do not mutate input.', None),
    ('generation', 'Define topo(nodes, edges) returning lexicographically smallest topological ordering as a list; edges are (prerequisite,dependent). Nodes are a list of distinct strings; edges are a list of pairs of listed nodes, possibly repeated, including self-loops. Do not mutate either list. Raise ValueError for cycles.', None),
    ('generation', 'Define runs(s) returning a list of (character,count) tuples for consecutive runs, including Unicode.', None),
    ('generation', 'Define shortest(grid,start,end) returning minimum number of orthogonal moves on a nonempty rectangular grid containing only 0=open,1=blocked, with both coordinates in bounds, or -1 if unreachable or either endpoint blocked. Coordinates are (row,column).', None),
    ('debugging', 'Fix lower_bound(a,x), returning first index with value >= x, or len(a). Input is a sorted random-access sequence; use O(log n) element accesses and O(1) auxiliary space. Existing code: def lower_bound(a,x):\n l,r=0,len(a)-1\n while l<r:\n  m=(l+r)//2\n  if a[m]<=x: l=m+1\n  else: r=m\n return l', None),
    ('debugging', 'Fix def add(x,items=[]):\n items.append(x)\n return items\n Omitted items must create a fresh list; explicitly supplied list must be mutated and returned.', None),
    ('debugging', 'Fix def unique(xs): return list(set(xs)). Preserve first occurrence order and support unhashable values using equality.', None),
    ('debugging', 'Fix def mean(xs): return sum(xs)/len(xs). Accept any iterable including generators, consume once, return None if empty.', None),
    ('instructions','Return exactly three uppercase words separated by commas without spaces: the reverse alphabetical ordering of PEAR, APPLE, PLUM. No punctuation besides commas. Do not include explanations, Markdown formatting, or any additional text.','PLUM,PEAR,APPLE'),
    ('instructions','From 8,3,7,4,3,2 retain odd values, remove duplicates preserving first appearance, multiply each by 2. Return only the resulting compact JSON array, without spaces. Do not include explanations, Markdown code fences, or any additional text.','[6,14]'),
    ('instructions','Return exactly two lines. First line: the number of letters in elephant. Second line: the word elephant reversed, lowercase. Do not include labels, explanations, Markdown formatting, blank lines, or any additional text.','8\ntnahpele'),
    ('instructions','Encode red as R, blue as B, green as G. Reverse red red green blue blue red, then remove consecutive duplicate symbols. Return only the resulting sequence of symbols, without spaces, explanations, Markdown formatting, or any additional text.','RBGR'),
    ('long_context','Use only ACTIVE records. Compute quantity times unit price minus credit.'+end+'\nACTIVE quantity=17\n'+filler(0,'Archive')+'\nACTIVE unit price=9\nARCHIVED quantity=999\n'+filler(1000,'Archive')+'\nACTIVE credit=4\nARCHIVED unit price=999','149'),
    ('long_context','Determine the current fee for region NORTH. Only approved policies apply; highest revision number wins, regardless of document order.'+end+'\nNORTH approved revision 7 fee 81\n'+filler(0,'Policy archive')+'\nNORTH draft revision 12 fee 999\nSOUTH approved revision 10 fee 52\n'+filler(1000,'Policy archive')+'\nNORTH approved revision 4 fee 35','81'),
    ('long_context','Find the total cost for order O17 by joining order, product and discount records. Cost = quantity times product price minus order discount.'+end+'\nOrder O17: product P42, quantity 8, discount D9\n'+filler(0,'Order archive')+'\nProduct P42: price 13\nProduct P17: price 99\n'+filler(1000,'Order archive')+'\nDiscount D9: amount 7\nDiscount D42: amount 90','97'),
    ('long_context','Trace the following Python functions. Archive records are comments, not executable code. What integer does main() return?'+end+'\ndef main(): return adjust(base(5))\n'+filler(0,'# Archive')+'\ndef adjust(x): return x*3-2\n'+filler(1000,'# Archive')+'\ndef base(x): return x+4','25'),
)

TARGETS = {f"INF-{i:02}": n for i, n in enumerate(SIZES, 1)}
COGNITIVE = {f"COG-{i:02}": task for i, task in enumerate(TASKS, 1)}
NAMES = {k: (f"Archive checkpoints and generation (~{n} input tokens)" if n
             else "Short database architecture prompt") for k, n in TARGETS.items()}
NAMES.update(zip(COGNITIVE, (
    "Shared work rate", "Set implication", "Conditional probability", "Critical path",
    "Merge closed intervals", "Topological ordering", "Unicode run lengths", "Shortest grid path",
    "Repair lower bound", "Repair mutable default", "Stable equality deduplication", "Single-pass mean",
    "Reverse alphabetical order", "Filter and encode JSON", "Count and reverse", "Reverse and compress",
    "Active records", "Policy revision", "Order join", "Trace dispersed functions",
), strict=True))
CODE_TASKS = {k for k, (_, _, key) in COGNITIVE.items() if key is None}


def prompt(code):
    if code in TARGETS:
        return make_prompt(TARGETS[code])[0]
    _, text, key = COGNITIVE[code]
    return PREFIX + text + (MODULE if key is None else "")
