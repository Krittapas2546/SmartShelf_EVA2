const express = require('express');
const cors = require('cors');
const app = express();
const PORT = 3001;

// Middleware
app.use(cors());
app.use(express.json());

// === Mock Data Storage ===
let shelfState = [
    { level: 1, block: 1, lots: [{ lot_no: 'ABC123DEF.01', tray_count: 5, biz: 'IS' }] },
    { level: 1, block: 2, lots: [{ lot_no: 'XYZ456GHI.02', tray_count: 3, biz: 'IS' }] },
    { level: 1, block: 3, lots: [] },
    { level: 2, block: 1, lots: [{ lot_no: 'DEF789JKL.03', tray_count: 8, biz: 'IS' }] },
    { level: 2, block: 2, lots: [] },
    { level: 2, block: 3, lots: [] }
];

let jobQueue = [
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
    },
    { 
        jobId: 'job_2', 
        biz: 'IS',
        shelf_id: 'SHELF001',
        lot_no: 'NEW789XYZ.04', 
        level: '1', 
        block: '3', 
        place_flg: '1',
        tray_count: '2',
        trn_status: '1',
        status: 'pending'
    }
];

// IP to Shelf mapping (Smart Shelf auto-detection)
const ipShelfMapping = {
    '192.168.1.100': 'SHELF001',
    '192.168.1.101': 'SHELF002', 
    '192.168.1.102': 'SHELF003',
    '43.72.20.238': 'SHELF001',  // Gateway IP
    '127.0.0.1': 'SHELF001',     // localhost
    '::1': 'SHELF001'            // localhost IPv6
};

const shelfConfig = {
    'SHELF001': {
        shelf_id: "SHELF001",
        shelf_name: "Smart Shelf Alpha",
        total_levels: 3,
        max_blocks: 4,
        inactive_cells: {
            "3-1": true,
            "3-2": true
        }
    },
    'SHELF002': {
        shelf_id: "SHELF002",
        shelf_name: "Smart Shelf Beta",
        total_levels: 2,
        max_blocks: 3,
        inactive_cells: {}
    }
};

const cellCapacities = {
    'SHELF001': {
        '1-1': 24, '1-2': 24, '1-3': 24, '1-4': 24,
        '2-1': 24, '2-2': 24, '2-3': 24, '2-4': 24,
        '3-1': 0,  '3-2': 0,  '3-3': 24, '3-4': 24
    },
    'SHELF002': {
        '1-1': 30, '1-2': 30, '1-3': 30,
        '2-1': 30, '2-2': 30, '2-3': 30
    }
};

let jobIdCounter = 2;

// === Utility Functions ===
function getClientIP(req) {
    return req.headers['x-forwarded-for'] || 
           req.headers['x-real-ip'] || 
           req.connection.remoteAddress || 
           req.socket.remoteAddress ||
           (req.connection.socket ? req.connection.socket.remoteAddress : null) ||
           req.ip;
}

function getShelfIdFromIP(req) {
    const clientIP = getClientIP(req);
    console.log(`📡 Client IP: ${clientIP}`);
    
    // Clean IP (remove ::ffff: prefix for IPv4-mapped IPv6)
    const cleanIP = clientIP.replace(/^::ffff:/, '');
    
    // Map IP to Shelf ID
    const shelfId = ipShelfMapping[cleanIP] || 'SHELF001'; // Default fallback
    console.log(`🏷️ Mapped to Shelf ID: ${shelfId}`);
    
    return shelfId;
}

function validateLotFormat(lotNo) {
    // Format: 9 alphanumeric + dot + 2 digits (ABC123DEF.01)
    const regex = /^[A-Z0-9]{9}\.[0-9]{2}$/;
    return regex.test(lotNo);
}

// === Core APIs that SmartShelf uses ===

// 1. Auto-detect Shelf ID from IP
app.get('/ShelfName', (req, res) => {
    const shelfId = getShelfIdFromIP(req);
    const config = shelfConfig[shelfId];
    
    if (!config) {
        return res.status(404).json({
            error: 'Shelf not found',
            shelf_id: shelfId
        });
    }
    
    console.log(`📋 GET /ShelfName - Auto-detected: ${shelfId}`);
    
    res.json({
        shelf_id: config.shelf_id,
        shelf_name: config.shelf_name,
        client_ip: getClientIP(req),
        message: 'Shelf information retrieved successfully'
    });
});

// 2. Get Shelf Configuration 
app.get('/api/shelf-config', (req, res) => {
    const shelfId = getShelfIdFromIP(req);
    const config = shelfConfig[shelfId];
    
    console.log(`📋 GET /api/shelf-config - Shelf: ${shelfId}`);
    
    res.json({
        shelf_id: config.shelf_id,
        shelf_name: config.shelf_name,
        total_levels: config.total_levels,
        max_blocks: config.max_blocks,
        inactive_cells: config.inactive_cells
    });
});

// 3. Get Layout (capacities + inactive cells)
app.post('/IoTManagement/shelf/layout', (req, res) => {
    const { shelf_id, update_flg } = req.body;
    const autoShelfId = shelf_id || getShelfIdFromIP(req);
    
    console.log(`📐 POST /IoTManagement/shelf/layout - Shelf: ${autoShelfId}, Update: ${update_flg}`);
    
    const config = shelfConfig[autoShelfId];
    const capacities = cellCapacities[autoShelfId];
    
    if (!config || !capacities) {
        return res.status(404).json({
            error: 'Shelf configuration not found',
            shelf_id: autoShelfId
        });
    }
    
    if (update_flg === "0") {
        // Read layout
        const layout = {};
        for (let level = 1; level <= config.total_levels; level++) {
            for (let block = 1; block <= config.max_blocks; block++) {
                const key = `${level}-${block}`;
                const positionName = `L${level}-B${block}`;
                
                layout[positionName] = {
                    capacity: capacities[key] || 24,
                    active: !config.inactive_cells[key],
                    level: level.toString(),
                    block: block.toString(),
                    position_name: positionName
                };
            }
        }
        
        res.json({
            status: 'success',
            shelf_id: autoShelfId,
            layout: layout
        });
    } else if (update_flg === "1") {
        // Write layout (store for future use)
        console.log(`💾 Layout updated for ${autoShelfId}`);
        res.json({
            status: 'success',
            shelf_id: autoShelfId,
            message: 'Layout updated successfully'
        });
    }
});

// 4. Get current Shelf State
app.get('/api/shelf-state', (req, res) => {
    const shelfId = getShelfIdFromIP(req);
    console.log(`📦 GET /api/shelf-state - Shelf: ${shelfId}`);
    
    res.json(shelfState);
});

// 5. Manage Shelf State (Read/Write)
app.post('/IoTManagement/shelf/shelfItem', (req, res) => {
    const { shelf_id, update_flg, shelf_state } = req.body;
    const autoShelfId = shelf_id || getShelfIdFromIP(req);
    
    console.log(`📦 POST /IoTManagement/shelf/shelfItem - Shelf: ${autoShelfId}, Update: ${update_flg}`);
    
    if (update_flg === "0") {
        // Read shelf state
        res.json({
            status: 'success',
            shelf_id: autoShelfId,
            shelf_state: shelfState
        });
    } else if (update_flg === "1") {
        // Write shelf state
        if (shelf_state && Array.isArray(shelf_state)) {
            shelfState = shelf_state;
            console.log(`💾 Shelf state updated for ${autoShelfId}`);
        }
        
        res.json({
            status: 'success',
            shelf_id: autoShelfId,
            message: 'Shelf state synchronized successfully'
        });
    }
});

// 6. Get Job Queue
app.get('/api/queue', (req, res) => {
    const shelfId = getShelfIdFromIP(req);
    const shelfJobs = jobQueue.filter(job => 
        job.status === 'pending' && job.shelf_id === shelfId
    );
    
    console.log(`📋 GET /api/queue - Shelf: ${shelfId} (${shelfJobs.length} jobs)`);
    res.json(shelfJobs);
});

// 7. Get Pending Jobs (with auto-load to queue)
app.get('/IoTManagement/shelf/requestID', (req, res) => {
    const shelfId = getShelfIdFromIP(req);
    const limit = parseInt(req.query.limit) || 20;
    
    const pendingJobs = jobQueue
        .filter(job => job.status === 'pending' && job.shelf_id === shelfId)
        .slice(0, limit);
    
    console.log(`⏳ GET /IoTManagement/shelf/requestID - Shelf: ${shelfId} (${pendingJobs.length} pending jobs)`);
    
    res.json({
        status: 'success',
        shelf_id: shelfId,
        pending_jobs: pendingJobs,
        count: pendingJobs.length
    });
});

// 8. 🆕 LMS Command API - สร้างงานใหม่
app.post('/lms/command', (req, res) => {
    const {
        biz,
        shelf_id: requestShelfId,
        lot_no,
        level,
        block,
        place_flg,
        trn_status,
        tray_count
    } = req.body;
    
    const autoShelfId = requestShelfId || getShelfIdFromIP(req);
    
    console.log(`📋 POST /lms/command - Creating job for Shelf: ${autoShelfId}, Lot: ${lot_no}`);
    
    // Validate required fields
    if (!biz || !lot_no || !level || !block || !place_flg) {
        return res.status(400).json({
            error: 'Missing required fields',
            required: ['biz', 'lot_no', 'level', 'block', 'place_flg']
        });
    }
    
    // Validate LOT format
    if (!validateLotFormat(lot_no)) {
        return res.status(400).json({
            error: 'Invalid LOT format',
            format: 'Expected: 9 alphanumeric + dot + 2 digits (e.g., ABC123DEF.01)',
            received: lot_no
        });
    }
    
    // Check for duplicate jobs
    const existingJob = jobQueue.find(job => 
        job.lot_no === lot_no && 
        job.shelf_id === autoShelfId && 
        job.status === 'pending'
    );
    
    if (existingJob) {
        return res.status(409).json({
            error: 'Duplicate job',
            message: `Job for LOT ${lot_no} already exists in queue`,
            existing_job: existingJob
        });
    }
    
    // Validate position for place jobs
    if (place_flg === "0") {  // หยิบ - ตรวจสอบว่ามีของอยู่หรือไม่
        const cellIndex = shelfState.findIndex(cell => 
            cell.level === parseInt(level) && cell.block === parseInt(block)
        );
        
        if (cellIndex === -1 || !shelfState[cellIndex].lots.find(lot => lot.lot_no === lot_no)) {
            return res.status(404).json({
                error: 'Item not found',
                message: `LOT ${lot_no} not found at L${level}B${block}`,
                action: 'pick'
            });
        }
    }
    
    // Create new job
    jobIdCounter++;
    const newJob = {
        jobId: `job_${jobIdCounter}`,
        biz,
        shelf_id: autoShelfId,
        lot_no,
        level: level.toString(),
        block: block.toString(), 
        place_flg: place_flg.toString(),
        trn_status: (trn_status || "1").toString(),
        tray_count: (tray_count || "1").toString(),
        status: 'pending',
        created_at: new Date().toISOString()
    };
    
    jobQueue.push(newJob);
    
    console.log(`✅ Job created: ${newJob.jobId} - ${newJob.lot_no} (${place_flg === '1' ? 'PLACE' : 'PICK'})`);
    
    res.status(201).json({
        status: 'success',
        message: 'Job created successfully',
        job: newJob
    });
});

// 9. Complete Job
app.post('/shelf/complete', (req, res) => {
    const {
        job_id,
        biz,
        shelf_id: requestShelfId,
        lot_no,
        level,
        block,
        place_flg,
        trn_status,
        tray_count,
        status
    } = req.body;
    
    const autoShelfId = requestShelfId || getShelfIdFromIP(req);
    
    console.log(`✅ POST /shelf/complete - Job: ${job_id}, Lot: ${lot_no}, Shelf: ${autoShelfId}`);
    
    // Find job in queue
    const jobIndex = jobQueue.findIndex(job => 
        (job.jobId === job_id || job.lot_no === lot_no) && 
        job.shelf_id === autoShelfId
    );
    
    if (jobIndex === -1) {
        return res.status(404).json({
            error: 'Job not found',
            job_id: job_id,
            lot_no: lot_no,
            shelf_id: autoShelfId
        });
    }
    
    const job = jobQueue[jobIndex];
    
    // Update shelf state based on job type
    const cellIndex = shelfState.findIndex(cell => 
        cell.level === parseInt(level || job.level) && 
        cell.block === parseInt(block || job.block)
    );
    
    if (cellIndex !== -1) {
        const targetLotNo = lot_no || job.lot_no;
        const targetTrayCount = parseInt(tray_count || job.tray_count);
        const actionFlag = place_flg || job.place_flg;
        
        if (actionFlag === '1') {
            // วางของ - เพิ่มใน shelf
            const existingLot = shelfState[cellIndex].lots.find(lot => lot.lot_no === targetLotNo);
            if (existingLot) {
                existingLot.tray_count += targetTrayCount;
            } else {
                shelfState[cellIndex].lots.push({
                    lot_no: targetLotNo,
                    tray_count: targetTrayCount,
                    biz: biz || job.biz
                });
            }
        } else {
            // หยิบของ - ลบจาก shelf
            shelfState[cellIndex].lots = shelfState[cellIndex].lots.filter(
                lot => lot.lot_no !== targetLotNo
            );
        }
    }
    
    // Remove job from queue
    jobQueue.splice(jobIndex, 1);
    
    const action = (place_flg || job.place_flg) === '1' ? 'PLACE' : 'PICK';
    console.log(`✅ Job completed: ${job_id} - ${lot_no || job.lot_no} (${action})`);
    
    res.json({
        status: 'success',
        message: 'Job completed successfully',
        job_id: job_id || job.jobId,
        lot_no: lot_no || job.lot_no,
        action: action,
        shelf_id: autoShelfId,
        updated_shelf_state: cellIndex !== -1 ? shelfState[cellIndex] : null
    });
});

// 10. LMS Check Shelf (ตรวจสอบตำแหน่งที่ถูกต้อง)
app.post('/api/shelf/askCorrectShelf', (req, res) => {
    const { lot_no } = req.body;
    const shelfId = getShelfIdFromIP(req);
    
    console.log(`🔍 POST /api/shelf/askCorrectShelf - LOT: ${lot_no}, Shelf: ${shelfId}`);
    
    if (!validateLotFormat(lot_no)) {
        return res.status(400).json({
            status: 'error',
            message: 'Invalid LOT format',
            code: 400,
            data: []
        });
    }
    
    // Mock LMS responses
    const mockLMSResponses = {
        'ABC123DEF.01': { shelf_name: 'SHELF001', level: 1, block: 1, found: true },
        'XYZ456GHI.02': { shelf_name: 'SHELF001', level: 1, block: 2, found: true },
        'DEF789JKL.03': { shelf_name: 'SHELF001', level: 2, block: 1, found: true },
        'NEW789XYZ.04': { shelf_name: 'SHELF001', level: 1, block: 3, found: true }
    };
    
    const lmsResponse = mockLMSResponses[lot_no];
    
    if (lmsResponse && lmsResponse.found) {
        res.json({
            status: 'success',
            correct_shelf_name: lmsResponse.shelf_name,
            lot_no: lot_no,
            level: lmsResponse.level,
            block: lmsResponse.block,
            position: `L${lmsResponse.level}B${lmsResponse.block}`,
            message: `LOT ${lot_no} should be at ${lmsResponse.shelf_name} position L${lmsResponse.level}B${lmsResponse.block}`
        });
    } else {
        res.status(404).json({
            status: 'error', 
            message: `LOT ${lot_no} not found in LMS database`,
            code: 404,
            data: []
        });
    }
});

// 11. Clear specific jobs (Cancel command)
app.post('/clearCommand', (req, res) => {
    const { shelf_id: requestShelfId, lot_no, level, block, biz } = req.body;
    const autoShelfId = requestShelfId || getShelfIdFromIP(req);
    
    console.log(`🗑️ POST /clearCommand - Canceling LOT: ${lot_no}, Shelf: ${autoShelfId}`);
    
    if (!lot_no) {
        return res.status(400).json({
            error: 'Missing lot_no',
            message: 'lot_no is required for job cancellation'
        });
    }
    
    const beforeCount = jobQueue.length;
    jobQueue = jobQueue.filter(job => 
        !(job.lot_no === lot_no && job.shelf_id === autoShelfId)
    );
    const afterCount = jobQueue.length;
    const removedCount = beforeCount - afterCount;
    
    if (removedCount > 0) {
        console.log(`🗑️ Removed ${removedCount} job(s) for LOT ${lot_no}`);
        res.json({
            status: 'success',
            message: `${removedCount} job(s) cancelled for LOT ${lot_no}`,
            removed_count: removedCount,
            lot_no: lot_no,
            shelf_id: autoShelfId
        });
    } else {
        res.status(404).json({
            status: 'not_found',
            message: `No pending jobs found for LOT ${lot_no}`,
            lot_no: lot_no,
            shelf_id: autoShelfId
        });
    }
});

// === Helper/Management APIs ===

// Add new job manually (for testing)
app.post('/api/add-job', (req, res) => {
    const { lot_no, level, block, place_flg, tray_count, biz } = req.body;
    const shelfId = getShelfIdFromIP(req);
    
    console.log(`➕ POST /api/add-job - Adding job for ${lot_no} on ${shelfId}`);
    
    jobIdCounter++;
    const newJob = {
        jobId: `job_${jobIdCounter}`,
        biz: biz || 'IS',
        shelf_id: shelfId,
        lot_no,
        level: level.toString(),
        block: block.toString(),
        place_flg: place_flg.toString(),
        tray_count: (tray_count || 1).toString(),
        trn_status: '1',
        status: 'pending',
        created_at: new Date().toISOString()
    };
    
    jobQueue.push(newJob);
    res.json({ success: true, job: newJob });
});

// Reset all data
app.post('/api/reset', (req, res) => {
    console.log('🔄 POST /api/reset - Resetting all data');
    
    // Reset to default state
    shelfState = [
        { level: 1, block: 1, lots: [{ lot_no: 'ABC123DEF.01', tray_count: 5, biz: 'IS' }] },
        { level: 1, block: 2, lots: [{ lot_no: 'XYZ456GHI.02', tray_count: 3, biz: 'IS' }] },
        { level: 1, block: 3, lots: [] },
        { level: 2, block: 1, lots: [{ lot_no: 'DEF789JKL.03', tray_count: 8, biz: 'IS' }] },
        { level: 2, block: 2, lots: [] },
        { level: 2, block: 3, lots: [] }
    ];
    
    jobQueue = [
        { 
            jobId: 'job_1', 
            biz: 'IS',
            shelf_id: 'SHELF001',
            lot_no: 'ABC123DEF.01', 
            level: '1', 
            block: '1', 
            place_flg: '0',
            tray_count: '5',
            trn_status: '1',
            status: 'pending'
        }
    ];
    
    jobIdCounter = 1;
    
    res.json({ success: true, message: 'All data reset to default' });
});

// Debug - view all data
app.get('/api/debug', (req, res) => {
    const shelfId = getShelfIdFromIP(req);
    
    res.json({
        client_info: {
            ip: getClientIP(req),
            detected_shelf: shelfId
        },
        shelfState,
        jobQueue: jobQueue.filter(job => job.shelf_id === shelfId),
        shelfConfig: shelfConfig[shelfId],
        cellCapacities: cellCapacities[shelfId],
        all_shelves: Object.keys(shelfConfig),
        ip_mapping: ipShelfMapping
    });
});

// Health check
app.get('/health', (req, res) => {
    res.json({ 
        status: 'ok', 
        message: 'Gateway Mock API is running',
        timestamp: new Date().toISOString(),
        detected_shelf: getShelfIdFromIP(req)
    });
});

// Root endpoint
app.get('/', (req, res) => {
    const shelfId = getShelfIdFromIP(req);
    res.json({
        message: 'Gateway Mock API for SmartShelf',
        version: '1.0.0',
        client_ip: getClientIP(req),
        detected_shelf: shelfId,
        endpoints: [
            'GET  /ShelfName - Auto-detect shelf from IP',
            'POST /lms/command - Create new job', 
            'POST /shelf/complete - Complete job',
            'GET  /api/queue - Get pending jobs',
            'POST /IoTManagement/shelf/layout - Manage layout',
            'POST /IoTManagement/shelf/shelfItem - Manage shelf state',
            'POST /api/shelf/askCorrectShelf - LMS position check',
            'POST /clearCommand - Cancel jobs',
            'POST /api/reset - Reset all data',
            'GET  /api/debug - View all data'
        ]
    });
});

// Start server
app.listen(PORT, () => {
    console.log(`🚀 Gateway Mock API running at http://localhost:${PORT}`);
    console.log(`📋 Main endpoints:`);
    console.log(`   GET  /ShelfName - Auto-detect shelf from IP`);
    console.log(`   POST /lms/command - Create new job (📋 MAIN COMMAND API)`);
    console.log(`   POST /shelf/complete - Complete job`);
    console.log(`   GET  /api/queue - Get pending jobs`);
    console.log(`   POST /IoTManagement/shelf/layout - Manage layout`);
    console.log(`   POST /IoTManagement/shelf/shelfItem - Manage shelf state`);
    console.log(`   POST /api/shelf/askCorrectShelf - LMS position check`);
    console.log(`   POST /clearCommand - Cancel jobs`);
    console.log(`   POST /api/reset - Reset all data`);
    console.log(`   GET  /api/debug - View all data`);
    console.log(`\n🌐 Smart Shelf IP Auto-detection:`);
    Object.entries(ipShelfMapping).forEach(([ip, shelf]) => {
        console.log(`   ${ip} → ${shelf}`);
    });
});