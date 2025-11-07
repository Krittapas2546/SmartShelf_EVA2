const axios = require('axios');

const BASE_URL = 'http://localhost:3001';

// Test functions
async function testAPI() {
    console.log('🧪 Testing Gateway Mock API...\n');

    try {
        // 1. Test Auto-detection
        console.log('1️⃣ Testing Auto-detection...');
        const shelfInfo = await axios.get(`${BASE_URL}/ShelfName`);
        console.log(`✅ Auto-detected: ${shelfInfo.data.shelf_id} (${shelfInfo.data.shelf_name})`);
        
        // 2. Test LMS Command (Create Job)
        console.log('\n2️⃣ Testing LMS Command...');
        const newJob = await axios.post(`${BASE_URL}/lms/command`, {
            biz: 'IS',
            lot_no: 'TEST123AB.99',
            level: '1',
            block: '4',
            place_flg: '1',
            tray_count: '10'
        });
        console.log(`✅ Job created: ${newJob.data.job.jobId} - ${newJob.data.job.lot_no}`);
        
        // 3. Test Get Queue
        console.log('\n3️⃣ Testing Job Queue...');
        const queue = await axios.get(`${BASE_URL}/api/queue`);
        console.log(`✅ Queue: ${queue.data.length} pending jobs`);
        
        // 4. Test LMS Check
        console.log('\n4️⃣ Testing LMS Check...');
        const lmsCheck = await axios.post(`${BASE_URL}/api/shelf/askCorrectShelf`, {
            lot_no: 'ABC123DEF.01'
        });
        console.log(`✅ LMS Check: ${lmsCheck.data.message}`);
        
        // 5. Test Layout
        console.log('\n5️⃣ Testing Layout...');
        const layout = await axios.post(`${BASE_URL}/IoTManagement/shelf/layout`, {
            update_flg: '0'
        });
        console.log(`✅ Layout: ${Object.keys(layout.data.layout).length} positions`);
        
        // 6. Test Complete Job
        console.log('\n6️⃣ Testing Job Completion...');
        const complete = await axios.post(`${BASE_URL}/shelf/complete`, {
            job_id: newJob.data.job.jobId,
            lot_no: 'TEST123AB.99',
            level: '1',
            block: '4',
            place_flg: '1',
            status: 'success'
        });
        console.log(`✅ Job completed: ${complete.data.message}`);
        
        console.log('\n🎉 All tests passed!');
        
    } catch (error) {
        console.error(`❌ Test failed: ${error.message}`);
        if (error.response) {
            console.error(`Response: ${error.response.status} - ${JSON.stringify(error.response.data)}`);
        }
    }
}

// Example API calls for different scenarios
async function showExamples() {
    console.log('\n📋 Example API Calls:\n');
    
    console.log('🔷 1. Create PLACE job:');
    console.log(`POST ${BASE_URL}/lms/command`);
    console.log(JSON.stringify({
        biz: 'IS',
        lot_no: 'ABC123DEF.01',
        level: '1',
        block: '1', 
        place_flg: '1',  // วาง
        tray_count: '5'
    }, null, 2));
    
    console.log('\n🔷 2. Create PICK job:');
    console.log(`POST ${BASE_URL}/lms/command`);
    console.log(JSON.stringify({
        biz: 'IS',
        lot_no: 'ABC123DEF.01',
        level: '1',
        block: '1',
        place_flg: '0',  // หยิบ
        tray_count: '5'
    }, null, 2));
    
    console.log('\n🔷 3. Complete job:');
    console.log(`POST ${BASE_URL}/shelf/complete`);
    console.log(JSON.stringify({
        job_id: 'job_1',
        lot_no: 'ABC123DEF.01',
        level: '1',
        block: '1',
        place_flg: '1',
        status: 'success'
    }, null, 2));
    
    console.log('\n🔷 4. Check LOT position:');
    console.log(`POST ${BASE_URL}/api/shelf/askCorrectShelf`);
    console.log(JSON.stringify({
        lot_no: 'ABC123DEF.01'
    }, null, 2));
    
    console.log('\n🔷 5. Auto-detect Shelf ID:');
    console.log(`GET ${BASE_URL}/ShelfName`);
    console.log('Returns: { shelf_id, shelf_name, client_ip }');
}

// Run tests if this file is executed directly
if (require.main === module) {
    showExamples();
    
    // Uncomment to run actual tests:
    // setTimeout(() => {
    //     testAPI();
    // }, 1000);
}

module.exports = { testAPI, showExamples };