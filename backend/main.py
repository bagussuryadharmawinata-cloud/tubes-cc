import time
from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine, Column, Integer, String, text, Date
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.exc import OperationalError
from passlib.context import CryptContext
from jose import JWTError, jwt
from datetime import datetime, timedelta, date
from pydantic import BaseModel

# ==============================================================================
# 1. KONFIGURASI DATABASE & JWT
# ==============================================================================
DATABASE_URL = "mysql+pymysql://root:password123@mysql_server/rental_db"
SECRET_KEY = "SUPER_RAHASIA_UNTUK_TUBES_CC"
ALGORITHM = "HS256"

engine = create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/login")

# ==============================================================================
# 2. MODEL DATABASE & PYDANTIC SCHEMA
# ==============================================================================
class Car(Base):
    __tablename__ = "cars"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100))
    price = Column(Integer)
    status = Column(String(50))
    rent_start = Column(Date, nullable=True)
    rent_end = Column(Date, nullable=True)
    image_url = Column(String(255), nullable=True) # Kolom Foto Mobil

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True)
    hashed_password = Column(String(100))
    role = Column(String(20))

class RentRequest(BaseModel):
    start_date: date
    end_date: date

# ==============================================================================
# 3. INISIALISASI FASTAPI & MIDDLEWARE
# ==============================================================================
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Membuka akses folder 'images' secara publik agar bisa diakses oleh browser
app.mount("/images", StaticFiles(directory="images"), name="images")

# ==============================================================================
# 4. PROSEDUR STARTUP & SEEDING DATA
# ==============================================================================
def init_db():
    retries = 10
    while retries > 0:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            Base.metadata.create_all(bind=engine)
            break
        except OperationalError:
            retries -= 1
            print("Menunggu MySQL Server siap... (3 detik)")
            time.sleep(3)

@app.on_event("startup")
def on_startup():
    init_db()
    db = SessionLocal()
    
    # Input data mobil bawaan beserta nama file gambarnya
    if db.query(Car).count() == 0:
        db.add_all([
            Car(name="Toyota Avanza", price=350000, status="Tersedia", image_url="avanza.jpg"),
            Car(name="Honda Brio", price=250000, status="Tersedia", image_url="brio.jpg"),
            Car(name="Mitsubishi Xpander", price=450000, status="Tersedia", image_url="xpander.jpg")
        ])
        db.commit()
        
    # Input akun bawaan untuk Admin dan Client jika belum ada
    admin_exist = db.query(User).filter(User.username == "admin").first()
    if not admin_exist:
        db.add(User(username="admin", hashed_password=pwd_context.hash("admin123"), role="admin"))
        
    client_exist = db.query(User).filter(User.username == "client").first()
    if not client_exist:
        db.add(User(username="client", hashed_password=pwd_context.hash("user123"), role="user"))
        
    db.commit()
    db.close()

# Dependency untuk mendapatkan session database
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# Dependency untuk mengecek token JWT dan mengambil info user yang sedang login
def info_user_sekarang(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None: 
            raise HTTPException(status_code=401, detail="Token tidak valid")
    except JWTError:
        raise HTTPException(status_code=401, detail="Token tidak valid")
        
    user = db.query(User).filter(User.username == username).first()
    if user is None: 
        raise HTTPException(status_code=401, detail="User tidak ditemukan")
    return user

# ==============================================================================
# 5. ENDPOINTS UTAMA (API)
# ==============================================================================
@app.post("/api/login")
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == form_data.username).first()
    if not user or not pwd_context.verify(form_data.password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Username atau password salah")
        
    waktu_habis = datetime.utcnow() + timedelta(minutes=60)
    token_jwt = jwt.encode({"sub": user.username, "exp": waktu_habis}, SECRET_KEY, algorithm=ALGORITHM)
    return {"access_token": token_jwt, "token_type": "bearer", "role": user.role}

@app.get("/api/cars")
def get_cars(db: Session = Depends(get_db)):
    return db.query(Car).all()

@app.put("/api/cars/{car_id}/status")
def update_status(car_id: int, new_status: str, user_sekarang: User = Depends(info_user_sekarang), db: Session = Depends(get_db)):
    if user_sekarang.role != "admin":
        raise HTTPException(status_code=403, detail="Akses ditolak! Hanya untuk Admin.")
        
    car = db.query(Car).filter(Car.id == car_id).first()
    if not car: 
        raise HTTPException(status_code=404, detail="Mobil tidak ditemukan")
        
    car.status = new_status
    # Jika diubah kembali ke Tersedia oleh admin, kosongkan tanggal rentalnya
    if new_status == "Tersedia":
        car.rent_start = None
        car.rent_end = None
        
    db.commit()
    return {"message": f"Status sukses diubah menjadi {new_status}"}

@app.post("/api/cars/{car_id}/rent")
def rent_car(car_id: int, req: RentRequest, user_sekarang: User = Depends(info_user_sekarang), db: Session = Depends(get_db)):
    if user_sekarang.role != "user":
        raise HTTPException(status_code=403, detail="Hanya role 'user' yang bisa menyewa mobil.")
        
    car = db.query(Car).filter(Car.id == car_id).first()
    if not car or car.status != "Tersedia":
        raise HTTPException(status_code=400, detail="Mobil tidak ditemukan atau sedang tidak tersedia.")
    
    # Validasi rentang tanggal maksimal 3 hari
    delta = req.end_date - req.start_date
    if delta.days < 1:
        raise HTTPException(status_code=400, detail="Tanggal selesai harus lebih besar dari tanggal mulai.")
    if delta.days > 3:
        raise HTTPException(status_code=400, detail="Maksimal penyewaan adalah 3 hari!")
        
    car.status = "Sedang Disewa"
    car.rent_start = req.start_date
    car.rent_end = req.end_date
    db.commit()
    return {"message": "Mobil berhasil disewa!"}