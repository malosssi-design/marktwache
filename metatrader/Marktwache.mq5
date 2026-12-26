//+------------------------------------------------------------------+
//| Marktwache fuer MetaTrader 5 - NUR DEMOKONTO                     |
//| Knoepfe Long / Short / Schliessen. Stop, Ziel und Positions-     |
//| groesse werden berechnet. Es wird nie von selbst eroeffnet.      |
//+------------------------------------------------------------------+
#property copyright "Marktwache"
#property version   "1.00"
#property description "Ein Klick fuer Long oder Short mit berechnetem Stop. Startet nur auf Demokonten."

#include <Trade/Trade.mqh>

input double InpRiskPct   = 1.0;   // Risiko pro Trade in % vom Kontostand
input double InpRewardR   = 2.0;   // Ziel als Vielfaches vom Stop
input double InpDayLoss   = 3.0;   // Tagesstopp bei Verlust in %
input double InpMaxMargin = 30.0;  // Hoechstens gebundenes Kapital je Trade in %
input int    InpHold      = 8;     // Haltedauer fuer den Stop in Kerzen
input long   InpMagic     = 20261226;

CTrade trade;
string P = "MWA_";

bool IsDemo() { return AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO; }

//--- Oberflaeche ----------------------------------------------------
void Button(string name, string text, int x, int w, color bg)
{
   string n = P + name;
   ObjectCreate(0, n, OBJ_BUTTON, 0, 0, 0);
   ObjectSetInteger(0, n, OBJPROP_CORNER, CORNER_LEFT_UPPER);
   ObjectSetInteger(0, n, OBJPROP_XDISTANCE, x);
   ObjectSetInteger(0, n, OBJPROP_YDISTANCE, 30);
   ObjectSetInteger(0, n, OBJPROP_XSIZE, w);
   ObjectSetInteger(0, n, OBJPROP_YSIZE, 40);
   ObjectSetInteger(0, n, OBJPROP_BGCOLOR, bg);
   ObjectSetInteger(0, n, OBJPROP_COLOR, clrWhite);
   ObjectSetInteger(0, n, OBJPROP_FONTSIZE, 12);
   ObjectSetString(0, n, OBJPROP_TEXT, text);
}

void Label(string name, string text, int y, color c)
{
   string n = P + name;
   if(ObjectFind(0, n) < 0)
   {
      ObjectCreate(0, n, OBJ_LABEL, 0, 0, 0);
      ObjectSetInteger(0, n, OBJPROP_CORNER, CORNER_LEFT_UPPER);
      ObjectSetInteger(0, n, OBJPROP_XDISTANCE, 12);
      ObjectSetInteger(0, n, OBJPROP_FONTSIZE, 10);
   }
   ObjectSetInteger(0, n, OBJPROP_YDISTANCE, y);
   ObjectSetInteger(0, n, OBJPROP_COLOR, c);
   ObjectSetString(0, n, OBJPROP_TEXT, text == "" ? " " : text);
}

void Zone(string name, double a, double b, color c)
{
   string n = P + name;
   datetime t1 = iTime(_Symbol, _Period, 0);
   datetime t2 = t1 + (datetime)(PeriodSeconds(_Period) * 20);
   if(ObjectFind(0, n) < 0)
   {
      ObjectCreate(0, n, OBJ_RECTANGLE, 0, t1, a, t2, b);
      ObjectSetInteger(0, n, OBJPROP_FILL, true);
      ObjectSetInteger(0, n, OBJPROP_BACK, true);
      ObjectSetInteger(0, n, OBJPROP_SELECTABLE, false);
   }
   ObjectSetInteger(0, n, OBJPROP_COLOR, c);
   ObjectMove(0, n, 0, t1, a);
   ObjectMove(0, n, 1, t2, b);
}

//--- Berechnung -----------------------------------------------------
// Abstand, den normales Schwanken zuletzt nur in etwa 1 von 5 Faellen erreicht haette
double StopShare()
{
   MqlRates r[];
   int n = CopyRates(_Symbol, _Period, 1, 300, r);
   int W = MathMax(1, InpHold);
   if(n < W + 40) return 0.0;
   double x[];
   int m = 0;
   ArrayResize(x, 2 * (n - W));
   for(int i = 0; i < n - W; i++)
   {
      double hi = r[i + 1].high, lo = r[i + 1].low;
      for(int j = i + 2; j <= i + W; j++)
      {
         hi = MathMax(hi, r[j].high);
         lo = MathMin(lo, r[j].low);
      }
      x[m++] = hi / r[i].close - 1.0;
      x[m++] = 1.0 - lo / r[i].close;
   }
   ArraySort(x);
   double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK), bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
   if(bid <= 0.0 || ask <= 0.0) return 0.0;
   return MathMax(x[(int)MathFloor(m * 0.8)], 3.0 * (ask - bid) / bid);
}

double ToTick(double price)
{
   double ts = SymbolInfoDouble(_Symbol, SYMBOL_TRADE_TICK_SIZE);
   if(ts <= 0.0) ts = _Point;
   return NormalizeDouble(MathRound(price / ts) * ts, _Digits);
}

struct Plan { bool ok; string why; double entry, sl, tp, lots, loss, win; };

void MakePlan(int dir, Plan &p)
{
   p.ok = false; p.why = ""; p.entry = p.sl = p.tp = p.lots = p.loss = p.win = 0.0;
   double s = StopShare();
   if(s <= 0.0) { p.why = "Zu wenig Kerzen oder kein Kurs"; return; }
   ENUM_ORDER_TYPE type = dir > 0 ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
   p.entry = SymbolInfoDouble(_Symbol, dir > 0 ? SYMBOL_ASK : SYMBOL_BID);
   double dist = MathMax(p.entry * s, SymbolInfoInteger(_Symbol, SYMBOL_TRADE_STOPS_LEVEL) * _Point * 1.2);
   p.sl = ToTick(p.entry - dir * dist);
   p.tp = ToTick(p.entry + dir * dist * InpRewardR);

   double one = 0.0, oneWin = 0.0, margin = 0.0;
   if(!OrderCalcProfit(type, _Symbol, 1.0, p.entry, p.sl, one) || one >= 0.0) { p.why = "Verlust nicht berechenbar"; return; }
   if(!OrderCalcProfit(type, _Symbol, 1.0, p.entry, p.tp, oneWin)) { p.why = "Gewinn nicht berechenbar"; return; }
   if(!OrderCalcMargin(type, _Symbol, 1.0, p.entry, margin)) { p.why = "Margin nicht berechenbar"; return; }

   double eq = AccountInfoDouble(ACCOUNT_EQUITY);
   double lots = eq * InpRiskPct / 100.0 / -one;
   if(margin > 0.0) lots = MathMin(lots, MathMin(eq, AccountInfoDouble(ACCOUNT_MARGIN_FREE)) * InpMaxMargin / 100.0 / margin);
   double step = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_STEP);
   double vmin = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MIN), vmax = SymbolInfoDouble(_Symbol, SYMBOL_VOLUME_MAX);
   if(step <= 0.0) step = 0.01;
   lots = MathMin(vmax, NormalizeDouble(MathFloor(lots / step + 1e-9) * step, 8));
   if(lots < vmin) { p.why = "Kleinste Groesse waere zu riskant fuer dieses Konto"; return; }
   p.lots = lots; p.loss = one * lots; p.win = oneWin * lots; p.ok = true;
}

double DayResult()
{
   datetime from = StringToTime(TimeToString(TimeCurrent(), TIME_DATE));
   double sum = 0.0;
   if(HistorySelect(from, TimeCurrent() + 60))
      for(int i = HistoryDealsTotal() - 1; i >= 0; i--)
      {
         ulong t = HistoryDealGetTicket(i);
         if(t == 0 || HistoryDealGetInteger(t, DEAL_MAGIC) != InpMagic) continue;
         sum += HistoryDealGetDouble(t, DEAL_PROFIT) + HistoryDealGetDouble(t, DEAL_COMMISSION) + HistoryDealGetDouble(t, DEAL_SWAP);
      }
   return sum;
}

// Eigene Position in diesem Markt
ulong MyPosition()
{
   for(int i = PositionsTotal() - 1; i >= 0; i--)
   {
      ulong t = PositionGetTicket(i);
      if(t > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic) return t;
   }
   return 0;
}

//--- Handel ---------------------------------------------------------
void Say(string s, color c = clrGold) { Label("msg", s, 146, c); Print("Marktwache: ", s); }

void Open(int dir)
{
   if(!IsDemo()) { Say("Gesperrt: kein Demokonto", clrTomato); return; }
   if(!TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) || !MQLInfoInteger(MQL_TRADE_ALLOWED)) { Say("Bitte oben 'Algo-Trading' einschalten", clrTomato); return; }
   if(MyPosition() > 0) { Say("Hier ist schon eine Position offen"); return; }
   if(DayResult() <= -AccountInfoDouble(ACCOUNT_BALANCE) * InpDayLoss / 100.0) { Say("Tagesstopp erreicht, heute kein neuer Trade", clrTomato); return; }
   Plan p;
   MakePlan(dir, p);
   if(!p.ok) { Say(p.why, clrTomato); return; }
   bool sent = dir > 0 ? trade.Buy(p.lots, _Symbol, 0.0, p.sl, p.tp, "Marktwache") : trade.Sell(p.lots, _Symbol, 0.0, p.sl, p.tp, "Marktwache");
   uint rc = trade.ResultRetcode();
   if(sent && (rc == TRADE_RETCODE_DONE || rc == TRADE_RETCODE_PLACED || rc == TRADE_RETCODE_DONE_PARTIAL))
      Say((dir > 0 ? "Long" : "Short") + " eroeffnet, " + DoubleToString(p.lots, 2) + " Lot", clrLimeGreen);
   else
      Say("Abgelehnt: " + trade.ResultRetcodeDescription(), clrTomato);
}

void CloseMine()
{
   ulong t = MyPosition();
   if(t == 0) { Say("Keine offene Position in diesem Markt"); return; }
   if(trade.PositionClose(t) && trade.ResultRetcode() == TRADE_RETCODE_DONE) Say("Geschlossen", clrLimeGreen);
   else Say("Schliessen fehlgeschlagen: " + trade.ResultRetcodeDescription(), clrTomato);
}

void Refresh()
{
   string cur = " " + AccountInfoString(ACCOUNT_CURRENCY);
   ulong t = MyPosition();
   if(t > 0)
   {
      double e = PositionGetDouble(POSITION_PRICE_OPEN), sl = PositionGetDouble(POSITION_SL), tp = PositionGetDouble(POSITION_TP);
      double now = PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP);
      bool buy = PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY;
      Label("l1", (buy ? "Long" : "Short") + " offen: " + DoubleToString(now, 2) + cur, 84, now >= 0 ? clrLimeGreen : clrTomato);
      Label("l2", "Stop und Ziel liegen beim Broker", 104, clrSilver);
      if(tp > 0.0) Zone("win", e, tp, C'25,95,60'); else ObjectDelete(0, P + "win");
      if(sl > 0.0) Zone("loss", e, sl, C'115,40,45'); else ObjectDelete(0, P + "loss");
   }
   else
   {
      ObjectDelete(0, P + "win");
      ObjectDelete(0, P + "loss");
      Plan a, b;
      MakePlan(1, a);
      MakePlan(-1, b);
      Label("l1", a.ok ? "Long: Ziel +" + DoubleToString(a.win, 2) + " / Stop " + DoubleToString(a.loss, 2) + cur + ", " + DoubleToString(a.lots, 2) + " Lot" : "Long: " + a.why, 84, clrLimeGreen);
      Label("l2", b.ok ? "Short: Ziel +" + DoubleToString(b.win, 2) + " / Stop " + DoubleToString(b.loss, 2) + cur + ", " + DoubleToString(b.lots, 2) + " Lot" : "Short: " + b.why, 104, clrTomato);
   }
   Label("l3", "DEMO. Heute: " + DoubleToString(DayResult(), 2) + cur, 124, clrSilver);
   ChartRedraw();
}

//--- Ereignisse -----------------------------------------------------
int OnInit()
{
   if(!IsDemo())
   {
      Alert("Marktwache laeuft nur auf Demokonten und wird beendet.");
      return INIT_FAILED;
   }
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetDeviationInPoints(20);
   trade.SetTypeFillingBySymbol(_Symbol);
   Button("long", "Long", 12, 90, C'20,120,75');
   Button("short", "Short", 108, 90, C'175,45,50');
   Button("close", "Schliessen", 204, 110, C'70,78,86');
   EventSetTimer(2);
   Refresh();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason) { EventKillTimer(); ObjectsDeleteAll(0, P); }
void OnTick() { }
void OnTimer() { Refresh(); }

void OnChartEvent(const int id, const long &lparam, const double &dparam, const string &sparam)
{
   if(id != CHARTEVENT_OBJECT_CLICK || StringFind(sparam, P) != 0) return;
   if(sparam == P + "long")  Open(1);
   if(sparam == P + "short") Open(-1);
   if(sparam == P + "close") CloseMine();
   ObjectSetInteger(0, sparam, OBJPROP_STATE, false);
   Refresh();
}
//+------------------------------------------------------------------+
