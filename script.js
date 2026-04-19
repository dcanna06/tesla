const canvas = document.getElementById('canvas');
const ctx = canvas.getContext('2d');
const engineBtn = document.getElementById('engineBtn');
const leftIndicator = document.getElementById('leftIndicator');
const rightIndicator = document.getElementById('rightIndicator');
const radioBtn = document.getElementById('radioBtn');
const coworkBtn = document.getElementById('coworkBtn');

// Set canvas to full screen
canvas.width = window.innerWidth;
canvas.height = window.innerHeight;

// Load Tesla interior, wheel, and car images
const interiorImage = new Image();
interiorImage.src = 'tesla-interior.jpg'; // Your right-hand-drive interior image
const wheelImage = new Image();
wheelImage.src = 'steering-wheel.png'; // Your wheel image
const carImage = new Image();
carImage.src = 'tesla-car.jpg'; // Image of a Tesla car

// Car state
let engineOn = false;
let steeringAngle = 0;
let leftBlink = false;
let rightBlink = false;
let radioOn = false;
let wipersOn = false;
let coworkOn = false;
let blinkCounter = 0;
let wiperAngle = 0; // Track wiper position (0 = left, 90 = right)

// Animation timing
let lastTime = 0;
const wiperSpeed = 0.05; // Controls wiper speed (adjust for faster/slower)

// Simulated sounds (add real audio files later)
const engineSound = new Audio(); // Placeholder: 'engine.mp3'
const radioSound = new Audio();  // Placeholder: 'radio.mp3'
const wiperSound = new Audio();  // Placeholder: 'wiper.mp3' for sound effect
engineSound.loop = true;
radioSound.loop = true;
wiperSound.loop = true;

function drawDashboard(timestamp) {
    // Draw the interior image as background
    if (interiorImage.complete) {
        ctx.drawImage(interiorImage, 0, 0, canvas.width, canvas.height);
    } else {
        ctx.fillStyle = "#000";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.fillStyle = "#FFF";
        ctx.font = "20px Arial";
        ctx.fillText("Loading Tesla Interior...", canvas.width / 2 - 100, canvas.height / 2);
    }

    // Steering wheel image (right-hand side)
    const wheelX = canvas.width * 0.75;
    const wheelY = canvas.height * 0.65;
    const wheelSize = canvas.width * 0.25;
    if (wheelImage.complete) {
        ctx.save();
        ctx.translate(wheelX, wheelY);
        ctx.rotate(steeringAngle * Math.PI / 180);
        ctx.drawImage(wheelImage, -wheelSize / 2, -wheelSize / 2, wheelSize, wheelSize);
        ctx.restore();
    }

    // Indicator stalk (right of wheel)
    const stalkX = wheelX + (wheelSize / 2) + 10;
    const stalkY = wheelY - 20;
    ctx.fillStyle = "rgba(51, 51, 51, 0.8)";
    ctx.fillRect(stalkX, stalkY, 40, 15);
    blinkCounter++;
    if (blinkCounter > 20) blinkCounter = 0;
    if (leftBlink && blinkCounter < 10) {
        ctx.fillStyle = "#FFA500";
        ctx.beginPath();
        ctx.moveTo(stalkX, stalkY + 7);
        ctx.lineTo(stalkX - 15, stalkY - 5);
        ctx.lineTo(stalkX - 15, stalkY + 20);
        ctx.fill();
    }
    if (rightBlink && blinkCounter < 10) {
        ctx.fillStyle = "#FFA500";
        ctx.beginPath();
        ctx.moveTo(stalkX + 40, stalkY + 7);
        ctx.lineTo(stalkX + 55, stalkY - 5);
        ctx.lineTo(stalkX + 55, stalkY + 20);
        ctx.fill();
    }

    // Touchscreen and controls (moved down by 1 cm)
    const screenX = canvas.width * 0.35;
    const screenY = canvas.height * 0.25 + 100; // 1 cm (100 pixels) lower
    const screenWidth = canvas.width * 0.3;
    const screenHeight = canvas.height * 0.3;

    // Draw touchscreen background
    ctx.fillStyle = "#111";
    ctx.fillRect(screenX, screenY, screenWidth, screenHeight);
    ctx.fillStyle = engineOn ? "#FFF" : "#555";

    // Engine status
    if (engineOn) {
        ctx.fillStyle = "rgba(255, 255, 255, 0.8)";
        ctx.fillText("READY", screenX + 10, screenY + 60);
    }

    // Draw Tesla car image on screen (centered, scaled to fit)
    if (carImage.complete) {
        const carScale = 0.8; // Scale to fit within screen, adjust as needed
        const carWidth = screenWidth * carScale;
        const carHeight = screenHeight * carScale;
        const carX = screenX + (screenWidth - carWidth) / 2;
        const carY = screenY + (screenHeight - carHeight) / 2;
        ctx.drawImage(carImage, carX, carY, carWidth, carHeight);
    }

    // Radio button on screen (small black button)
    const radioX = screenX + screenWidth - 60;
    const radioY = screenY + screenHeight - 30;
    ctx.fillStyle = radioOn ? "rgba(0, 255, 0, 0.7)" : "rgba(0, 0, 0, 0.7)";
    ctx.fillRect(radioX, radioY, 50, 20);
    ctx.fillStyle = "#FFF";
    ctx.font = "12px Arial";
    ctx.fillText(radioOn ? "ON" : "OFF", radioX + 5, radioY + 15);

    // Wipers button on screen (small black button)
    const wipersX = screenX + 10;
    const wipersY = screenY + screenHeight - 30;
    ctx.fillStyle = wipersOn ? "rgba(0, 255, 0, 0.7)" : "rgba(0, 0, 0, 0.7)";
    ctx.fillRect(wipersX, wipersY, 50, 20);
    ctx.fillStyle = "#FFF";
    ctx.font = "12px Arial";
    ctx.fillText("Wipers", wipersX + 5, wipersY + 15);

    // Cowork mode indicator on touchscreen
    const coworkX = screenX + (screenWidth / 2) - 30;
    const coworkY = screenY + 15;
    ctx.fillStyle = coworkOn ? "rgba(0, 200, 255, 0.85)" : "rgba(30, 30, 30, 0.7)";
    ctx.fillRect(coworkX, coworkY, 60, 22);
    ctx.fillStyle = "#FFF";
    ctx.font = "11px Arial";
    ctx.fillText(coworkOn ? "COWORK ON" : "COWORK", coworkX + 4, coworkY + 15);

    // Wiper animation (if on)
    if (wipersOn) {
        const deltaTime = (timestamp - lastTime) / 1000; // Time difference in seconds
        lastTime = timestamp;

        // Update wiper angle (oscillate between 0 and 90 degrees)
        wiperAngle += wiperSpeed * deltaTime * 180; // Convert to degrees per second
        if (wiperAngle >= 90) {
            wiperAngle = 90;
            wiperSpeed = -wiperSpeed; // Reverse direction
        } else if (wiperAngle <= 0) {
            wiperAngle = 0;
            wiperSpeed = Math.abs(wiperSpeed); // Reverse direction
        }

        // Draw wiper blades on the windshield (upper part of image)
        ctx.strokeStyle = "#000";
        ctx.lineWidth = 5;
        ctx.beginPath();

        // Left wiper (starts from left, sweeps right)
        const wiperBaseX = canvas.width * 0.1; // Left edge of windshield
        const wiperBaseY = canvas.height * 0.1; // Top of windshield
        const wiperTipX = wiperBaseX + Math.cos(wiperAngle * Math.PI / 180) * (canvas.width * 0.4); // Extend to right
        const wiperTipY = wiperBaseY + Math.sin(wiperAngle * Math.PI / 180) * (canvas.height * 0.2);
        ctx.moveTo(wiperBaseX, wiperBaseY);
        ctx.lineTo(wiperTipX, wiperTipY);
        ctx.stroke();

        // Right wiper (starts from right, sweeps left)
        const rightWiperBaseX = canvas.width * 0.9; // Right edge of windshield
        const rightWiperTipX = rightWiperBaseX - Math.cos(wiperAngle * Math.PI / 180) * (canvas.width * 0.4);
        const rightWiperTipY = wiperBaseY + Math.sin(wiperAngle * Math.PI / 180) * (canvas.height * 0.2);
        ctx.moveTo(rightWiperBaseX, wiperBaseY);
        ctx.lineTo(rightWiperTipX, rightWiperTipY);
        ctx.stroke();
    }

    // Play wiper sound if wipers are on
    if (wipersOn && !wiperSound.playing) {
        wiperSound.play();
    } else if (!wipersOn && wiperSound.playing) {
        wiperSound.pause();
        wiperSound.currentTime = 0;
    }
}

function update(timestamp) {
    drawDashboard(timestamp);
    requestAnimationFrame(update);
}

// Resize canvas if window changes
window.onresize = () => {
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
};

// Button controls
engineBtn.onclick = () => {
    engineOn = !engineOn;
    engineBtn.textContent = engineOn ? "Stop Engine" : "Start Engine";
    if (engineOn) engineSound.play();
    else engineSound.pause();
};

leftIndicator.onclick = () => {
    leftBlink = !leftBlink;
    if (leftBlink) rightBlink = false;
};

rightIndicator.onclick = () => {
    rightBlink = !rightBlink;
    if (rightBlink) leftBlink = false;
};

radioBtn.onclick = () => {
    radioOn = !radioOn;
    if (radioOn) radioSound.play();
    else radioSound.pause();
};

coworkBtn.onclick = () => {
    coworkOn = !coworkOn;
    coworkBtn.textContent = coworkOn ? "Cowork: ON" : "Cowork Mode";
};

// Add wipers button functionality
canvas.onclick = (e) => {
    const rect = canvas.getBoundingClientRect();
    const clickX = e.clientX - rect.left;
    const clickY = e.clientY - rect.top;

    // Check if wipers button is clicked (small button on touchscreen)
    const wipersX = canvas.width * 0.35 + 10;
    const wipersY = (canvas.height * 0.25 + 100) + (canvas.height * 0.3) - 30;
    const wipersWidth = 50;
    const wipersHeight = 20;

    if (clickX >= wipersX && clickX <= wipersX + wipersWidth &&
        clickY >= wipersY && clickY <= wipersY + wipersHeight) {
        wipersOn = !wipersOn;
    }

    // Check if radio button is clicked
    const radioX = canvas.width * 0.65 - 60;
    const radioY = (canvas.height * 0.25 + 100) + (canvas.height * 0.3) - 30;
    const radioWidth = 50;
    const radioHeight = 20;

    if (clickX >= radioX && clickX <= radioX + radioWidth &&
        clickY >= radioY && clickY <= radioY + radioHeight) {
        radioOn = !radioOn;
        if (radioOn) radioSound.play();
        else radioSound.pause();
    }
};

// Touch support for wipers and radio buttons
canvas.ontouchstart = (e) => {
    const rect = canvas.getBoundingClientRect();
    const touchX = e.touches[0].clientX - rect.left;
    const touchY = e.touches[0].clientY - rect.top;

    // Check if wipers button is tapped
    const wipersX = canvas.width * 0.35 + 10;
    const wipersY = (canvas.height * 0.25 + 100) + (canvas.height * 0.3) - 30;
    const wipersWidth = 50;
    const wipersHeight = 20;

    if (touchX >= wipersX && touchX <= wipersX + wipersWidth &&
        touchY >= wipersY && touchY <= wipersY + wipersHeight) {
        wipersOn = !wipersOn;
        e.preventDefault();
    }

    // Check if radio button is tapped
    const radioX = canvas.width * 0.65 - 60;
    const radioY = (canvas.height * 0.25 + 100) + (canvas.height * 0.3) - 30;
    const radioWidth = 50;
    const radioHeight = 20;

    if (touchX >= radioX && touchX <= radioX + radioWidth &&
        touchY >= radioY && touchY <= radioY + radioHeight) {
        radioOn = !radioOn;
        if (radioOn) radioSound.play();
        else radioSound.pause();
        e.preventDefault();
    }
};

// Steering wheel control (mouse)
let dragging = false;
let lastAngle = 0;
canvas.onmousedown = (e) => {
    dragging = true;
    const rect = canvas.getBoundingClientRect();
    const mouseX = e.clientX - rect.left;
    const mouseY = e.clientY - rect.top;
    const dx = mouseX - (canvas.width * 0.75);
    const dy = mouseY - (canvas.height * 0.65);
    lastAngle = Math.atan2(dy, dx) * 180 / Math.PI;
};
canvas.onmousemove = (e) => {
    if (dragging) {
        const rect = canvas.getBoundingClientRect();
        const mouseX = e.clientX - rect.left;
        const mouseY = e.clientY - rect.top;
        const dx = mouseX - (canvas.width * 0.75);
        const dy = mouseY - (canvas.height * 0.65);
        const newAngle = Math.atan2(dy, dx) * 180 / Math.PI;
        const angleDiff = newAngle - lastAngle;
        steeringAngle += angleDiff;
        if (steeringAngle > 45) steeringAngle = 45;  // Limit max left turn
        if (steeringAngle < -45) steeringAngle = -45; // Limit max right turn
        lastAngle = newAngle;
    }
};
canvas.onmouseup = () => {
    dragging = false;
    steeringAngle = 0; // Reset to center
};

// Touch support for iPad (steering wheel)
canvas.ontouchmove = (e) => {
    if (dragging) {
        e.preventDefault();
        const rect = canvas.getBoundingClientRect();
        const touchX = e.touches[0].clientX - rect.left;
        const touchY = e.touches[0].clientY - rect.top;
        const dx = touchX - (canvas.width * 0.75);
        const dy = touchY - (canvas.height * 0.65);
        const newAngle = Math.atan2(dy, dx) * 180 / Math.PI;
        const angleDiff = newAngle - lastAngle;
        steeringAngle += angleDiff;
        if (steeringAngle > 45) steeringAngle = 45;  // Limit max left turn
        if (steeringAngle < -45) steeringAngle = -45; // Limit max right turn
        lastAngle = newAngle;
    }
};

// Start animation once all images load
let imagesLoaded = 0;
const startIfLoaded = () => {
    imagesLoaded++;
    if (imagesLoaded === 3) {
        requestAnimationFrame(update);
    }
};
interiorImage.onload = startIfLoaded;
wheelImage.onload = startIfLoaded;
carImage.onload = startIfLoaded;