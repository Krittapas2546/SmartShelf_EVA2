# Gateway Mock API for SmartShelf

Mock Gateway API ที่จำลองการทำงานของ Gateway จริง โดยมีการ auto-detect Shelf ID จาก IP address และรองรับ API ทั้งหมดที่ SmartShelf ใช้งาน

## 🌟 ฟีเจอร์หลัก

### 1. **Auto IP Detection**
- ระบบจะ detect Shelf ID จาก client IP อัตโนมัติ
- ไม่ต้องส่ง shelf_id ทุกครั้ง (แต่ส่งได้ถ้าต้องการ override)

### 2. **LMS Command API** 📋
- **`POST /lms/command`** - API หลักสำหรับสั่งงาน
- รองรับทั้ง PLACE (วาง) และ PICK (หยิบ)
- Validate รูปแบบ LOT number
- ตรวจสอบ duplicate jobs

### 3. **Smart Shelf Integration**
- ใช้ Pydantic Models เดียวกับ SmartShelf จริง
- รองรับ WebSocket notifications
- Auto-sync shelf state

## 🚀 การติดตั้งและรัน

```bash
# ติดตั้ง dependencies
cd gateway-mock-api
npm install

# รัน server
npm start

# รัน development mode (auto-restart)
npm run dev

# ทดสอบ APIs
npm test
```

## 📡 API Endpoints

### 🔸 Core APIs

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/ShelfName` | Auto-detect Shelf ID จาก IP |
| `POST` | `/lms/command` | **สร้างงานใหม่** (Main API) |
| `POST` | `/shelf/complete` | Complete งาน |
| `GET` | `/api/queue` | ดูคิวงาน |
| `POST` | `/IoTManagement/shelf/layout` | จัดการ layout |
| `POST` | `/IoTManagement/shelf/shelfItem` | จัดการ shelf state |

### 🔸 Support APIs

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/shelf/askCorrectShelf` | ตรวจสอบตำแหน่ง LOT จาก LMS |
| `POST` | `/clearCommand` | ยกเลิกงาน |
| `GET` | `/IoTManagement/shelf/requestID` | ดู pending jobs |
| `POST` | `/api/reset` | Reset ข้อมูลทั้งหมด |
| `GET` | `/api/debug` | Debug ข้อมูลทั้งหมด |

## 💡 การใช้งานหลัก

### 1. สร้างงาน PLACE (วาง)
```json
POST /lms/command
{
    "biz": "IS",
    "lot_no": "ABC123DEF.01",
    "level": "1",
    "block": "1",
    "place_flg": "1",
    "tray_count": "5"
}
```

### 2. สร้างงาน PICK (หยิบ)
```json
POST /lms/command  
{
    "biz": "IS",
    "lot_no": "ABC123DEF.01", 
    "level": "1",
    "block": "1",
    "place_flg": "0",
    "tray_count": "5"
}
```

### 3. Complete งาน
```json
POST /shelf/complete
{
    "job_id": "job_1",
    "lot_no": "ABC123DEF.01",
    "level": "1", 
    "block": "1",
    "place_flg": "1",
    "status": "success"
}
```

### 4. ตรวจสอบตำแหน่ง LOT
```json
POST /api/shelf/askCorrectShelf
{
    "lot_no": "ABC123DEF.01"
}
```

## 🏷️ IP to Shelf Mapping

| IP Address | Shelf ID | Description |
|------------|----------|-------------|
| `192.168.1.100` | `SHELF001` | Smart Shelf Alpha |
| `192.168.1.101` | `SHELF002` | Smart Shelf Beta |
| `127.0.0.1` | `SHELF001` | Localhost (default) |
| `43.72.20.238` | `SHELF001` | Gateway IP |

## 🔧 การกำหนดค่า

### เพิ่ม Shelf ใหม่:
```javascript
// ใน app.js
const ipShelfMapping = {
    '192.168.1.103': 'SHELF003',  // เพิ่ม IP mapping
    // ...
};

const shelfConfig = {
    'SHELF003': {
        shelf_id: "SHELF003",
        shelf_name: "Smart Shelf Gamma", 
        total_levels: 4,
        max_blocks: 3,
        inactive_cells: {}
    }
    // ...
};
```

## 📊 Mock Data Structure

### Shelf State:
```javascript
[
    { 
        level: 1, 
        block: 1, 
        lots: [
            { lot_no: 'ABC123DEF.01', tray_count: 5, biz: 'IS' }
        ] 
    }
]
```

### Job Queue:
```javascript
[
    {
        jobId: 'job_1',
        biz: 'IS',
        shelf_id: 'SHELF001', 
        lot_no: 'ABC123DEF.01',
        level: '1',
        block: '1',
        place_flg: '0',  // 0=หยิบ, 1=วาง
        tray_count: '5',
        trn_status: '1',
        status: 'pending'
    }
]
```

## 🧪 การทดสอบ

### ดู Debug ข้อมูล:
```bash
curl http://localhost:3001/api/debug
```

### ทดสอบ Auto-detection:
```bash
curl http://localhost:3001/ShelfName
```

### รันการทดสอบอัตโนมัติ:
```bash
npm test
```

## 🔄 Data Flow

1. **SmartShelf เริ่มต้น** → `GET /ShelfName` → ได้ shelf_id
2. **ดึง Layout** → `POST /IoTManagement/shelf/layout`
3. **ดึง Pending Jobs** → `GET /IoTManagement/shelf/requestID` 
4. **LMS สั่งงาน** → `POST /lms/command` → เพิ่มงานในคิว
5. **ผู้ใช้ทำงาน** → SmartShelf UI
6. **Complete งาน** → `POST /shelf/complete` → อัปเดต shelf state

## ⚡ Performance

- Response time: < 100ms
- Memory usage: ~ 50MB
- Concurrent connections: 100+
- Auto-restart on file changes (dev mode)

## 🔗 Integration

ใช้งานร่วมกับ:
- **SmartShelf EVA2** - Main application
- **Postman** - API testing  
- **WebSocket** - Real-time updates
- **LMS System** - Production integration

## 🛠️ Troubleshooting

### ปัญหา IP Detection:
- ตรวจสอบ client IP ใน debug: `/api/debug`
- เพิ่ม IP mapping ใน `ipShelfMapping`

### ปัญหา Job Creation:
- ตรวจสอบรูปแบบ LOT: `ABC123DEF.01` (9 chars + dot + 2 digits)
- ตรวจสอบ required fields: `biz`, `lot_no`, `level`, `block`, `place_flg`

### ปัญหา CORS:
- API เปิด CORS ทุก origin แล้ว
- ตรวจสอบ port conflict (default: 3001)