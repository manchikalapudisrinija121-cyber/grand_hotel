from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional
from datetime import date
import uuid
from database import get_db_connection

app = FastAPI(title="The Grand Hotel Management API")

# Allow requests from local frontend and Vercel deployment
origins = [
    "http://localhost:5173",
    "https://react-srinija-2.vercel.app",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Pydantic Models ---
class FoodItem(BaseModel):
    name: str
    category: str
    price: float
    is_available: bool = True
    description: Optional[str] = None

class ExpenseItem(BaseModel):
    title: str
    category: str
    amount: float
    payment_mode: str = "Cash"
    expense_date: Optional[date] = None
    notes: Optional[str] = None

class InventoryItem(BaseModel):
    item_name: str
    category: Optional[str] = None
    quantity: float
    unit: str
    reorder_level: float = 5.00

class BillItemInput(BaseModel):
    food_id: int
    quantity: int
    unit_price: float

class BillCreate(BaseModel):
    customer_name: Optional[str] = "Walk-in"
    table_number: Optional[str] = None
    tax_amount: float = 0.00
    discount: float = 0.00
    payment_method: str = "Cash"
    payment_status: str = "Paid"
    items: List[BillItemInput]

# --- 1. Health Check ---
@app.get("/")
def read_root():
    return {"status": "online", "message": "The Grand Hotel Backend API is running"}

# --- 2. Dashboard Metrics ---
@app.get("/api/dashboard")
def get_dashboard_metrics():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT 
                    COALESCE(SUM(grand_total), 0) AS today_sales,
                    COUNT(*) AS total_orders
                FROM hotel.bills
                WHERE DATE(billed_at) = CURRENT_DATE;
            """)
            sales_data = cur.fetchone()

            cur.execute("""
                SELECT COALESCE(SUM(amount), 0) AS today_expenses
                FROM hotel.expenses
                WHERE expense_date = CURRENT_DATE;
            """)
            expense_data = cur.fetchone()

            today_sales = float(sales_data["today_sales"])
            today_expenses = float(expense_data["today_expenses"])
            today_profit = today_sales - today_expenses

            return {
                "today_sales": today_sales,
                "total_orders": sales_data["total_orders"],
                "today_expenses": today_expenses,
                "today_profit": today_profit
            }
    finally:
        conn.close()

# --- 3. Food Management (/food) ---
@app.get("/api/food")
def get_food_items():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM hotel.food_items ORDER BY food_id DESC;")
            return cur.fetchall()
    finally:
        conn.close()

@app.post("/api/food")
def add_food_item(item: FoodItem):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO hotel.food_items (name, category, price, is_available, description)
                VALUES (%s, %s, %s, %s, %s) RETURNING *;
                """,
                (item.name, item.category, item.price, item.is_available, item.description)
            )
            new_item = cur.fetchone()
            conn.commit()
            return new_item
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()


# --- 4. Billing & Orders (/billing) ---
@app.get("/api/bills")
def get_bills():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM hotel.bills ORDER BY billed_at DESC;")
            return cur.fetchall()
    finally:
        conn.close()

@app.post("/api/bills")
def create_bill(bill: BillCreate):
    conn = get_db_connection()
    try:
        subtotal = sum(i.unit_price * i.quantity for i in bill.items)
        grand_total = subtotal + bill.tax_amount - bill.discount
        bill_number = f"BILL-{uuid.uuid4().hex[:6].upper()}"

        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO hotel.bills (
                    bill_number, customer_name, table_number, subtotal, 
                    tax_amount, discount, grand_total, payment_method, payment_status
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) 
                RETURNING bill_id, bill_number, billed_at;
                """,
                (
                    bill_number, bill.customer_name, bill.table_number, subtotal,
                    bill.tax_amount, bill.discount, grand_total, bill.payment_method, bill.payment_status
                )
            )
            bill_row = cur.fetchone()
            bill_id = bill_row["bill_id"]

            for item in bill.items:
                item_total = item.unit_price * item.quantity
                cur.execute(
                    """
                    INSERT INTO hotel.bill_items (bill_id, food_id, quantity, unit_price, total_price)
                    VALUES (%s, %s, %s, %s, %s);
                    """,
                    (bill_id, item.food_id, item.quantity, item.unit_price, item_total)
                )
            conn.commit()
            return {
                "bill_id": bill_id,
                "bill_number": bill_number,
                "grand_total": grand_total,
                "status": "created"
            }
    except Exception as e:
        conn.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        conn.close()

# --- 5. Daily Expenses (/expenses) ---
@app.get("/api/expenses")
def get_expenses():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM hotel.expenses ORDER BY expense_date DESC, expense_id DESC;")
            return cur.fetchall()
    finally:
        conn.close()

@app.post("/api/expenses")
def add_expense(expense: ExpenseItem):
    conn = get_db_connection()
    try:
        exp_date = expense.expense_date or date.today()
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO hotel.expenses (title, category, amount, payment_mode, expense_date, notes)
                VALUES (%s, %s, %s, %s, %s, %s) RETURNING *;
                """,
                (expense.title, expense.category, expense.amount, expense.payment_mode, exp_date, expense.notes)
            )
            new_expense = cur.fetchone()
            conn.commit()
            return new_expense
    finally:
        conn.close()

# --- 6. Inventory (/inventory) ---
@app.get("/api/inventory")
def get_inventory():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM hotel.inventory ORDER BY item_id ASC;")
            return cur.fetchall()
    finally:
        conn.close()

@app.get("/api/inventory/low-stock")
def get_low_stock_inventory():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT item_id, item_name, quantity, unit, reorder_level 
                FROM hotel.inventory 
                WHERE quantity <= reorder_level;
            """)
            return cur.fetchall()
    finally:
        conn.close()

@app.post("/api/inventory")
def add_inventory(item: InventoryItem):
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO hotel.inventory (item_name, category, quantity, unit, reorder_level)
                VALUES (%s, %s, %s, %s, %s) RETURNING *;
                """,
                (item.item_name, item.category, item.quantity, item.unit, item.reorder_level)
            )
            new_inv = cur.fetchone()
            conn.commit()
            return new_inv
    finally:
        conn.close()

# --- 7. Reports (/reports) ---
@app.get("/api/reports/top-items")
def get_top_selling_items():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT f.name, SUM(bi.quantity) AS total_sold, SUM(bi.total_price) AS total_revenue
                FROM hotel.bill_items bi
                JOIN hotel.food_items f ON bi.food_id = f.food_id
                GROUP BY f.name
                ORDER BY total_sold DESC;
            """)
            return cur.fetchall()
    finally:
        conn.close()

@app.get("/api/reports/daily-summary")
def get_daily_reports():
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT DATE(billed_at) as date, SUM(grand_total) as revenue, COUNT(*) as orders
                FROM hotel.bills
                GROUP BY DATE(billed_at)
                ORDER BY date DESC
                LIMIT 30;
            """)
            return cur.fetchall()
    finally:
        conn.close()
