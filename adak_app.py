class DB:
    def setup(self, path):
        self.c = sqlite3.connect(path)
        self.c.executescript("""
        CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, username TEXT UNIQUE,
            salt TEXT, pw TEXT, role TEXT);
        CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY, name TEXT, phone TEXT);
        CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY, customer_id INTEGER,
            kind TEXT, amount REAL, jdate TEXT, gdate TEXT, note TEXT);
        CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, customer_id INTEGER, status TEXT);
        CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY, amount REAL, date TEXT);
        CREATE TABLE IF NOT EXISTS withdrawals(id INTEGER PRIMARY KEY, person TEXT,
            amount REAL, date TEXT);
        CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, name TEXT UNIQUE,
            unit TEXT, qty REAL DEFAULT 0, min_qty REAL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS movements(id INTEGER PRIMARY KEY, item_id INTEGER,
            kind TEXT, amount REAL, note TEXT, date TEXT);
        CREATE TABLE IF NOT EXISTS checks(id INTEGER PRIMARY KEY, party TEXT, amount REAL,
            due TEXT, due_g TEXT, kind TEXT, status TEXT);
        """)
        if self.q("SELECT COUNT(*) FROM items") == 0:
            for n in ("ورق ۸۰", "ورق ۱۰۰", "ورق دستگاه ۸۰", "ورق دستگاه ۱۰۰",
                      "ورق دستگاه ۸۰ فوم‌دار", "ریل", "ایزوپولی"):
                self.c.execute("INSERT INTO items(name,unit) VALUES(?,?)", (n, "عدد"))
            self.c.commit()
    def q(self, sql, args=()):
        return self.c.execute(sql, args).fetchone()[0] or 0
    def hashpw(self, pw, salt):
        return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 100000).hex()
    def has_users(self):
        return self.q("SELECT COUNT(*) FROM users") > 0
    def create_admin(self, u, p):
        salt = secrets.token_hex(8)
        self.c.execute("INSERT INTO users(username,salt,pw,role) VALUES(?,?,?,?)",
                       (u, salt, self.hashpw(p, salt), "admin"))
        self.c.commit()
    def login(self, u, p):
        r = self.c.execute("SELECT salt,pw FROM users WHERE username=?", (u,)).fetchone()
        return bool(r) and r[1] == self.hashpw(p, r[0])
    def add_customer(self, name, phone):
        if self.q("SELECT COUNT(*) FROM customers WHERE lower(name)=lower(?)", (name,)) > 0:
            return False
        self.c.execute("INSERT INTO customers(name,phone) VALUES(?,?)", (name, phone))
        self.c.commit()
        return True
    def customers_summary(self):
        return self.c.execute(
            "SELECT c.id,c.name,c.phone,"
            "COALESCE(SUM(CASE WHEN l.kind='sale' THEN l.amount END),0),"
            "COALESCE(SUM(CASE WHEN l.kind='pay' THEN l.amount END),0) "
            "FROM customers c LEFT JOIN ledger l ON l.customer_id=c.id "
            "GROUP BY c.id ORDER BY c.id").fetchall()
    def add_entry(self, cid, kind, amount, jdate, gdate, note):
        self.c.execute("INSERT INTO ledger(customer_id,kind,amount,jdate,gdate,note) VALUES(?,?,?,?,?,?)",
                       (cid, kind, amount, jdate, gdate, note))
        self.c.commit()
    def history(self, cid):
        return self.c.execute("SELECT kind,amount,jdate,note FROM ledger WHERE customer_id=? "
                              "ORDER BY gdate,id", (cid,)).fetchall()
    def items(self):
        return self.c.execute(
            "SELECT i.id,i.name,i.unit,i.qty,i.min_qty,"
            "(SELECT COUNT(*) FROM movements WHERE item_id=i.id) FROM items i ORDER BY i.id").fetchall()
    def add_item(self, name, unit, minq):
        try:
            self.c.execute("INSERT INTO items(name,unit,min_qty) VALUES(?,?,?)", (name, unit, minq))
            self.c.commit()return True
        except sqlite3.IntegrityError:
            return False
    def set_min(self, iid, m):
        self.c.execute("UPDATE items SET min_qty=? WHERE id=?", (m, iid))
        self.c.commit()
    def move(self, iid, kind, amount, note=""):
        cur = self.q("SELECT qty FROM items WHERE id=?", (iid,))
        if kind == "out" and amount > cur:
            return False
        new = cur + amount if kind == "in" else cur - amount
        self.c.execute("UPDATE items SET qty=? WHERE id=?", (new, iid))
        self.c.execute("INSERT INTO movements(item_id,kind,amount,note,date) VALUES(?,?,?,?,?)",
                       (iid, kind, amount, note, datetime.date.today().isoformat()))
        self.c.commit()
        return True
    def add_check(self, party, amount, due, due_g, kind):
        self.c.execute("INSERT INTO checks(party,amount,due,due_g,kind,status) VALUES(?,?,?,?,?,'pending')",
                       (party, amount, due, due_g, kind))
        self.c.commit()
    def checks(self):
        return self.c.execute("SELECT id,party,amount,due,due_g,kind,status FROM checks "
                              "ORDER BY status='passed', due_g").fetchall()
    def pass_check(self, cid):
        self.c.execute("UPDATE checks SET status='passed' WHERE id=?", (cid,))
        self.c.commit()
    def alerts(self):
        out = []
        for iid, n, u, q, m, mv in self.items():
            if (m > 0 and q <= m) or (q <= 0 and mv > 0):
                if q <= 0:
                    out.append("موجودی %s تمام شده، باید تهیه شود" % n)
                else:
                    out.append("موجودی %s کم شده (%s %s مانده)، باید تهیه شود" % (n, qty(q), u))
        today = datetime.date.today()
        for cid, party, amt, due, dg, kind, st in self.checks():
            if st != "pending":
                continue
            d = (datetime.date.fromisoformat(dg) - today).days
            k = "دریافتی" if kind == "in" else "پرداختی"
            if d < 0:
                out.append("چک %s %s (%s تومان) %s روز از سررسید گذشته" % (k, party, money(amt), pd(-d)))
            elif d == 0:
                out.append("امروز موقع پاس شدن چک %s %s (%s تومان) است" % (k, party, money(amt)))
            elif d <= 2:
                out.append("%s روز تا پاس شدن چک %s %s (%s تومان) مانده" % (pd(d), k, party, money(amt)))
        return out

def flabel(text="", **kw):
    kw.setdefault("halign", "center")
    kw.setdefault("color", GOLD)
    lb = Label(text=fa(text), **kw)
    lb.bind(size=lambda *a: setattr(lb, "text_size", lb.size))
    return lb

def gbtn(text, **kw):
    return Button(text=fa(text), background_normal="", background_color=GOLD,
                  color=BLACK, size_hint_y=None, height=dp(48), **kw)

def inp(hint):
    return TextInput(hint_text=fa(hint), multiline=False, size_hint_y=None, height=dp(44))

def card(title, value):
    b = BoxLayout(orientation="vertical", padding=dp(8), size_hint_y=None, height=dp(90))
    with b.canvas.before:
        Color(*GRAY)
        bg = RoundedRectangle(radius=[dp(10)])
    def upd(*a):
        bg.pos, bg.size = b.pos, b.size
    b.bind(pos=upd, size=upd)
    b.add_widget(flabel(title, color=(0.8, 0.8, 0.8, 1), font_size="13sp"))
    b.add_widget(flabel(value, font_size="18sp", bold=True))
    return b

def vgrid(spacing=4):
    g = GridLayout(cols=1, spacing=dp(spacing), size_hint_y=None)
    g.bind(minimum_height=g.setter("height"))
    return g

class Login(Screen):
    def build(self, app):
        self.app = app
        root = BoxLayout(orientation="vertical", padding=dp(24), spacing=dp(12))
        root.add_widget(flabel(APP_NAME, font_size="26sp", bold=True))
        root.add_widget(flabel(MAKER, font_size="14sp", size_hint_y=None, height=dp(30)))
        self.user = TextInput(hint_text="username", multiline=False,size_hint_y=None, height=dp(48))
        self.pw = TextInput(hint_text="password", password=True, multiline=False,
                            size_hint_y=None, height=dp(48))
        root.add_widget(self.user)
        root.add_widget(self.pw)
        self.msg = flabel("", size_hint_y=None, height=dp(30), color=RED)
        root.add_widget(self.msg)
        self.btn = gbtn("")
        self.btn.bind(on_release=self.go)
        root.add_widget(self.btn)
        root.add_widget(BoxLayout())
        self.add_widget(root)
        self.refresh()
    def refresh(self):
        self.btn.text = fa("ورود" if self.app.db.has_users() else "ساخت حساب مدیر اصلی")
    def go(self, *a):
        u, p, db = self.user.text.strip(), self.pw.text, self.app.db
        if not u or len(p) < 4:
            self.msg.text = fa("نام کاربری و رمز (حداقل ۴ کاراکتر) را وارد کنید")
            return
        if not db.has_users():
            db.create_admin(u, p)
        elif not db.login(u, p):
            self.msg.text = fa("نام کاربری یا رمز اشتباه است")
            return
        self.msg.text = ""
        self.pw.text = ""
        self.app.go("home")

class Home(Screen):
    def build(self, app):
        self.app = app
        root = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(10))
        root.add_widget(flabel(APP_NAME, font_size="24sp", bold=True,
                               size_hint_y=None, height=dp(44)))
        root.add_widget(flabel(MAKER, font_size="12sp", size_hint_y=None, height=dp(22)))
        self.al = vgrid()
        sv = ScrollView(size_hint_y=None, height=dp(140))
        sv.add_widget(self.al)
        root.add_widget(sv)
        for t, n in (("داشبورد", "dash"), ("مشتریان و پرداخت‌ها", "customers"),
                     ("انبار و مواد اولیه", "stock"), ("چک‌ها", "checks")):
            b = gbtn(t)
            b.bind(on_release=lambda x, n=n: app.go(n))
            root.add_widget(b)
        out = gbtn("خروج")
        out.bind(on_release=lambda *a: app.go("login", "right"))
        root.add_widget(out)
        root.add_widget(BoxLayout())
        self.add_widget(root)
    def refresh(self):
        self.al.clear_widgets()
        al = self.app.db.alerts()
        if not al:
            self.al.add_widget(flabel("هشداری وجود ندارد", size_hint_y=None,
                                      height=dp(34), color=DIM))
        for a in al:
            self.al.add_widget(flabel(a, size_hint_y=None, height=dp(48), color=RED))

class Page(Screen):
    title = ""
    def build(self, app):
        self.app = app
        root = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(8))
        head = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        back = gbtn("بازگشت", size_hint_x=None, width=dp(100))
        back.bind(on_release=lambda *a: app.go("home", "right"))
        head.add_widget(back)
        head.add_widget(flabel(self.title, font_size="20sp", bold=True))
        root.add_widget(head)
        sv = ScrollView()
        self.body = vgrid(8)
        sv.add_widget(self.body)
        root.add_widget(sv)
        self.add_widget(root)
        self.setup()
    def setup(self):
        pass
    def refresh(self):
        pass

class Dash(Page):
    title = "داشبورد"
    def setup(self):
        self.grid = GridLayout(cols=2, spacing=dp(8), size_hint_y=None)
        self.grid.bind(minimum_height=self.grid.setter("height"))
        self.body.add_widget(self.grid)
    def refresh(self):
        q = self.app.db.q
        today = datetime.date.today().isoformat()
        month = today[:7] + "%"
        sales = q("SELECT SUM(amount) FROM ledger WHERE kind='sale'")
        income = q("SELECT SUM(amount) FROM ledger WHERE kind='pay'")
        exp = q("SELECT SUM(amount) FROM expenses")items = [
            ("فروش امروز", q("SELECT SUM(amount) FROM ledger WHERE kind='sale' AND gdate=?", (today,))),
            ("فروش ماه جاری", q("SELECT SUM(amount) FROM ledger WHERE kind='sale' AND gdate LIKE ?", (month,))),
            ("مجموع درآمد", income),
            ("مجموع هزینه‌ها", exp),
            ("سود و زیان", income - exp),
            ("بدهی مشتریان", sales - income),
            ("مجموع برداشت‌ها", q("SELECT SUM(amount) FROM withdrawals")),
            ("تعداد مشتریان", q("SELECT COUNT(*) FROM customers")),
            ("سفارش‌های در حال تولید", q("SELECT COUNT(*) FROM orders WHERE status='در حال تولید'")),
            ("آماده تحویل", q("SELECT COUNT(*) FROM orders WHERE status='آماده تحویل'")),
        ]
        self.grid.clear_widgets()
        for t, v in items:
            self.grid.add_widget(card(t, money(v)))

class Customers(Page):
    title = "مشتریان و پرداخت‌ها"
    def setup(self):
        b = self.body
        self.map = {}
        self.msg = flabel("", size_hint_y=None, height=dp(30), color=RED)
        b.add_widget(self.msg)
        b.add_widget(flabel("افزودن مشتری جدید", size_hint_y=None, height=dp(30)))
        self.cn = inp("نام مشتری")
        self.cp = inp("شماره تماس")
        b.add_widget(self.cn)
        b.add_widget(self.cp)
        add = gbtn("افزودن مشتری")
        add.bind(on_release=self.add_customer)
        b.add_widget(add)
        b.add_widget(flabel("ثبت فروش یا پرداخت مشتری", size_hint_y=None, height=dp(30)))
        self.sp = Spinner(text=fa("انتخاب مشتری"), size_hint_y=None, height=dp(44))
        self.sp.bind(text=lambda *a: self.show_history())
        self.amt = inp("مبلغ (تومان)")
        self.dt = inp("تاریخ شمسی (خالی = امروز)")
        self.note = inp("توضیح (اختیاری)")
        for w in (self.sp, self.amt, self.dt, self.note):
            b.add_widget(w)
        row = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(6))
        for t, k in (("ثبت فروش", "sale"), ("ثبت پرداخت", "pay")):
            bt = gbtn(t)
            bt.bind(on_release=lambda x, k=k: self.act(k))
            row.add_widget(bt)
        b.add_widget(row)
        b.add_widget(flabel("وضعیت حساب مشتریان", size_hint_y=None, height=dp(30)))
        self.lst = vgrid()
        b.add_widget(self.lst)
        b.add_widget(flabel("سوابق مشتری انتخاب‌شده", size_hint_y=None, height=dp(30)))
        self.hist = vgrid()
        b.add_widget(self.hist)
    def add_customer(self, *a):
        n = self.cn.text.strip()
        if not n:
            self.msg.text = fa("نام مشتری را وارد کنید")
            return
        if not self.app.db.add_customer(n, self.cp.text.strip()):
            self.msg.text = fa("این مشتری قبلا ثبت شده است")
            return
        self.msg.text = ""
        self.cn.text = ""
        self.cp.text = ""
        self.refresh()
    def act(self, kind):
        cid = self.map.get(self.sp.text)
        try:
            a = toint(self.amt.text)
        except Exception:
            a = None
        d = entry_date(self.dt.text)
        if not cid or a is None or a <= 0 or not d:
            self.msg.text = fa("مشتری، مبلغ و تاریخ (مثل ۱۴۰۵/۰۹/۲۵) را درست وارد کنید")
            return
        self.app.db.add_entry(cid, kind, a, d[0], d[1], self.note.text.strip())
        self.msg.text = ""
        self.amt.text = ""
        self.dt.text = ""
        self.note.text = ""
        self.refresh()
    def refresh(self):
        rows = self.app.db.customers_summary()
        self.map = {fa(r[1]): r[0] for r in rows}
        self.sp.values = list(self.map)
        self.lst.clear_widgets()
        for cid, name, phone, sale, pay in rows:
            rem = sale - pay
            if rem < 0:
                tail = "بستانکار: %s تومان" % money(-rem)
            else:
                tail = "مانده: %s تومان" % money(rem)s = "%s | فروش: %s | پرداخت: %s | %s" % (name, money(sale), money(pay), tail)
            self.lst.add_widget(flabel(s, size_hint_y=None, height=dp(56),
                                       color=RED if rem > 0 else GOLD, halign="right"))
        self.show_history()
    def show_history(self):
        self.hist.clear_widgets()
        cid = self.map.get(self.sp.text)
        if not cid:
            return
        bal = 0
        out = []
        for kind, amt, j, note in self.app.db.history(cid):
            bal += amt if kind == "sale" else -amt
            s = "%s | %s %s تومان | مانده: %s" % (
                pd(j), "فروش" if kind == "sale" else "پرداخت", money(amt), money(bal))
            if note:
                s += " | " + note
            out.append(s)

        for s in out:
            self.hist.add_widget(
                flabel(s, size_hint_y=None, height=dp(48),
                       color=GOLD, halign="right")
            )
            class Checks(Page):
    title = "چک‌ها"

    def setup(self):
        b = self.body

        self.msg = flabel(
            "",
            size_hint_y=None,
            height=dp(30),
            color=RED
        )
        b.add_widget(self.msg)

        self.party = inp("نام شخص")
        self.amount = inp("مبلغ")
        self.date = inp("تاریخ سررسید")

        self.kind = Spinner(
            text=fa("دریافتی"),
            values=(
                fa("دریافتی"),
                fa("پرداختی")
            ),
            size_hint_y=None,
            height=dp(44)
        )

        b.add_widget(self.party)
        b.add_widget(self.amount)
        b.add_widget(self.date)
        b.add_widget(self.kind)

        btn = gbtn("ثبت چک")
        btn.bind(on_release=self.add_check)
        b.add_widget(btn)

        self.lst = vgrid()
        b.add_widget(self.lst)


    def add_check(self, *a):
        if not self.party.text.strip():
            self.msg.text = fa("نام شخص را وارد کنید")
            return

        try:
            amount = int(self.amount.text.replace(",", ""))
        except:
            self.msg.text = fa("مبلغ اشتباه است")
            return

        self.app.db.add_check(
            self.party.text.strip(),
            amount,
            self.date.text.strip(),
            self.kind.text
        )

        self.party.text = ""
        self.amount.text = ""
        self.date.text = ""

        self.msg.text = ""
        self.refresh()


    def refresh(self):
        self.lst.clear_widgets()

        for row in self.app.db.checks():
            self.lst.add_widget(
                flabel(
                    str(row),
                    size_hint_y=None,
                    height=dp(45),
                    halign="right"
                )
            )
          class AdakApp(App):
    def build(self):
        Window.clearcolor = BLACK

        self.db = DB()
        self.db.setup(os.path.join(HERE, "adak.db"))

        sm = ScreenManager(transition=SlideTransition())

        self.screens = {
            "login": Login(),
            "home": Home(),
            "dash": Dash(),
            "customers": Customers(),
            "stock": Stock(),
            "checks": Checks()
        }

        for name, screen in self.screens.items():
            screen.build(self)
            sm.add_widget(screen)
            screen.name = name

        self.sm = sm
        return sm

    def go(self, name, direction="left"):
        self.sm.transition.direction = direction
        self.sm.current = name

        screen = self.screens.get(name)
        if screen and hasattr(screen, "refresh"):
            screen.refresh()


if name == "main":
    AdakApp().run()
