"""Lua 5.0's compile-time limits, checked on a script's syntax tree (0.548).

The game compiles each script when its level loads; a script over one of
these limits fails to compile and the game says no more than "ran <name>:
false" (or nothing). luacheck only parses; this measures what Lua 5.0's
code generator would hit (lparser.c / lcode.c / llimits.h, 5.0.2):

- MAXVARS 200: active local variables in one function ("too many local
  variables"), counting parameters, a vararg function's 'arg', and a for
  loop's hidden locals (numeric: 3 with its variable; generic: 2 + its names);
- MAXUPVALUES 32: outer locals one function uses ("too many upvalues"),
  including those it only passes on to a function inside it;
- MAXSTACK 250: registers one function needs at once ("function or
  expression too complex"): its active locals plus the temporaries of the
  deepest expression (an estimate, from how lcode.c lays out calls, tables
  and operators; it errs high, not low);
- LUA_MAXPARSERLEVEL 200: nested expressions ("chunk has too many syntax
  levels"): every subexpression, call argument, table field and bracket
  nests one level, and a chain of '..' (right-associative) one per piece;
- MAXARG_Bx 262143: constants in one function;
- MAXARG_sBx 131071: instructions a jump crosses ("control structure too
  long"), estimated as syntax nodes in a loop's or an if's block.

check(source) returns problems as text (empty: within every limit)."""

from .luarun import parse

MAXVARS = 200
MAXUPVALUES = 32
MAXSTACK = 250
MAXPARSERLEVEL = 200
MAXCONSTANTS = 262143
MAXJUMP = 131071
FIELDS_PER_FLUSH = 32           # lopcodes.h LFIELDS_PER_FLUSH (5.0)


class _Func:
    def __init__(self, node, parent):
        self.node, self.parent = node, parent
        self.scopes = [set()]       # names in each open block
        self.active = 0             # active local count (MAXVARS)
        self.max_active = 0
        self.max_regs = 0
        self.upvalues = set()
        self.constants = set()

    def declare(self, names, hidden=0):
        self.active += len(names) + hidden
        self.max_active = max(self.max_active, self.active)
        self.scopes[-1].update(names)

    def has(self, name):
        return any(name in s for s in self.scopes)


def _nodes(n):
    """Syntax nodes under n (an instruction estimate)."""
    if isinstance(n, tuple):
        return 1 + sum(_nodes(c) for c in n[2:])
    if isinstance(n, list):
        return sum(_nodes(c) for c in n)
    return 0


class _Checker:
    def __init__(self):
        self.problems = []
        self.f = None
        self.deep = set()
        self.base = 0               # the parser's depth where the function's statements start

    def problem(self, line, text):
        if len(self.problems) < 20:
            self.problems.append(f"line {line}: {text}")

    # -- functions ------------------------------------------------------
    def function(self, node, line):
        _, fline, params, vararg, body, name = node
        f = _Func(node, self.f)
        self.f = f
        f.declare(params + (["arg"] if vararg else []))
        self.block(body, new_scope=False)
        self.f = f.parent
        where = f"function {name} (line {fline})" if name != "main chunk" else "the script's main chunk"
        if f.max_active > MAXVARS:
            self.problem(fline, f"{where} has {f.max_active} local variables at once: Lua 5.0 allows "
                                f"{MAXVARS} (\"too many local variables\")")
        if len(f.upvalues) > MAXUPVALUES:
            self.problem(fline, f"{where} uses {len(f.upvalues)} outer locals: Lua 5.0 allows {MAXUPVALUES} "
                                f"(\"too many upvalues\"); e.g. {', '.join(sorted(f.upvalues)[:6])}")
        if f.max_regs > MAXSTACK:
            self.problem(fline, f"{where} needs about {f.max_regs} registers at once: Lua 5.0 allows "
                                f"{MAXSTACK} (\"function or expression too complex\")")
        if len(f.constants) > MAXCONSTANTS:
            self.problem(fline, f"{where} has {len(f.constants)} constants: Lua 5.0 allows {MAXCONSTANTS}")
        if _nodes(body) > MAXJUMP and name != "main chunk":
            self.problem(fline, f"{where} is about {_nodes(body)} instructions long: a jump in Lua 5.0 "
                                f"reaches {MAXJUMP} (\"control structure too long\")")
        return 1

    def use(self, name):
        """A name read or written: an upvalue if an outer function's local."""
        f = self.f
        if f.has(name):
            return
        chain, g = [f], f.parent
        while g is not None:
            if g.has(name):
                for h in chain:     # every function between them carries it
                    h.upvalues.add(name)
                return
            chain.append(g)
            g = g.parent

    # -- blocks and statements ------------------------------------------
    def block(self, stats, new_scope=True, line=0):
        f = self.f
        if new_scope:
            f.scopes.append(set())
        before = f.active
        if new_scope and line and _nodes(stats) > MAXJUMP:
            self.problem(line, f"a block of about {_nodes(stats)} instructions: a jump in Lua 5.0 reaches "
                               f"{MAXJUMP} (\"control structure too long\")")
        for st in stats:
            self.statement(st)
        if new_scope:
            f.scopes.pop()
            f.active = before

    def regs(self, need):
        f = self.f
        f.max_regs = max(f.max_regs, f.active + need)

    def statement(self, st):
        k, line = st[0], st[1]
        if k == "do":
            self.block(st[2], line=line)
        elif k == "while":
            self.regs(self.expr(st[2], self.base + 1))
            self.block(st[3], line=line)
        elif k == "repeat":
            f = self.f
            f.scopes.append(set())
            before = f.active
            for s in st[2]:
                self.statement(s)
            self.regs(self.expr(st[3], self.base + 1))        # the condition sees the block's locals
            f.scopes.pop()
            f.active = before
        elif k == "if":
            for c, b in st[2]:
                self.regs(self.expr(c, self.base + 1))
                self.block(b, line=line)
            if st[3] is not None:
                self.block(st[3], line=line)
        elif k == "fornum":
            _, _, var, a, b, c, body = st
            need = 0
            for i, e in enumerate(x for x in (a, b, c) if x is not None):
                need = max(need, i + self.expr(e, self.base + 1))
            self.regs(max(need, 3))
            f = self.f
            f.scopes.append(set())
            before = f.active
            f.declare([var], hidden=2)
            self.block(body, line=line)
            f.scopes.pop()
            f.active = before
        elif k == "forin":
            _, _, names, exprs, body = st
            self.regs(max(self.explist(exprs, self.base + 1), 3))
            f = self.f
            f.scopes.append(set())
            before = f.active
            f.declare(names, hidden=2)
            self.regs(len(names) + 3)
            self.block(body, line=line)
            f.scopes.pop()
            f.active = before
        elif k == "funcstat":
            path = st[2]
            self.use(path[0])
            self.function(st[3], line)
            self.regs(2)
        elif k == "localfunc":
            self.f.declare([st[2]])
            self.function(st[3], line)
        elif k == "local":
            self.regs(max(self.explist(st[3], self.base + 1), len(st[2])))
            self.f.declare(st[2])
        elif k == "assign":
            pre = 0
            for t in st[2]:
                if t[0] == "name":
                    self.use(t[2])
                else:
                    pre += max(1, self.expr(t, self.base + 1)) + 1     # its table and key held until the store
            self.regs(pre + max(self.explist(st[3], self.base + 1), len(st[2])))
        elif k == "callstat":
            self.regs(self.expr(st[2], self.base + 1))
        elif k == "return":
            self.regs(self.explist(st[2], self.base + 1))

    # -- expressions ----------------------------------------------------
    def explist(self, exprs, level):
        """Registers for values put one after another."""
        need = 0
        for i, e in enumerate(exprs):
            need = max(need, i + self.expr(e, level))
        return max(need, len(exprs))

    def level(self, line, level):
        if level > MAXPARSERLEVEL:
            if line in self.deep:           # once per line
                return False
            self.deep.add(line)
            self.problem(line, f"expressions nested {level} deep: Lua 5.0 allows {MAXPARSERLEVEL} "
                               "(\"chunk has too many syntax levels\"; a long chain of '..' nests one per piece)")
            return False
        return True

    def expr(self, e, level):
        """Registers the expression needs (its value's included); level: how
        deep the parser is."""
        k, line = e[0], e[1]
        if not self.level(line, level):
            return 1
        if k == "const":
            if isinstance(e[2], (str, float)):
                self.f.constants.add(e[2])
            return 1
        if k == "vararg":
            return 1
        if k == "name":
            self.use(e[2])
            return 1
        if k == "function":
            base, self.base = self.base, level      # the depth carries into its body (5.0's nestlevel)
            self.function(e, line)
            self.base = base
            return 1
        if k == "paren":
            return self.expr(e[2], level + 1)
        if k in ("not", "neg"):
            return self.expr(e[2], level + 1)
        if k == "binop":
            op, l, r = e[2], e[3], e[4]
            if op == "..":
                # a concatenation's pieces go in consecutive registers
                pieces, n = [], e
                while n[0] == "binop" and n[2] == "..":
                    pieces.append(n[3])
                    n = n[4]
                pieces.append(n)
                need = 0
                for i, p in enumerate(pieces):
                    need = max(need, i + self.expr(p, level + i + (0 if i == 0 else 1)))
                return need
            return max(self.expr(l, level), 1 + self.expr(r, level + 1))
        if k == "index":
            return max(self.expr(e[2], level), 1 + self.expr(e[3], level + 1))
        if k == "call":
            fn = self.expr(e[2], level)
            return max(fn, 1 + self.explist(e[3], level + 1))
        if k == "method":
            obj = self.expr(e[2], level)
            self.f.constants.add(e[3])
            return max(obj, 2 + self.explist(e[4], level + 1))
        if k == "table":
            need, pos = 1, 0
            for key, val in e[2]:
                if key is None:
                    need = max(need, 1 + pos + self.expr(val, level + 1))
                    pos = (pos + 1) % FIELDS_PER_FLUSH
                else:
                    need = max(need, 1 + max(self.expr(key, level + 1), 1 + self.expr(val, level + 1)))
            return need
        return 1


def check(source):
    """Problems as text: where the script breaks one of Lua 5.0's limits
    (empty: none). A script that doesn't parse gives no problems here
    (luacheck.check reports those)."""
    try:
        tree = parse(source)
    except Exception:
        return []
    c = _Checker()
    c.function(("function", 1, [], False, tree, "main chunk"), 1)      # 5.0's main chunk has no 'arg' 
    return c.problems
