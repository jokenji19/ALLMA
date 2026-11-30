/* ALLMA's presence, loaded only on the identity page. */
(() => {
    'use strict';

    const element = name => document.getElementById('identity-3d-' + name);
    const card = document.getElementById('personality-identity');
    const canvas = element('canvas');
    const stage = canvas.parentElement;
    const fallback = document.getElementById('personality-portrait-live');
    const phaseLabel = element('phase');
    const audio = element('track');
    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    const maxAngle = 35;
    const vertexSource = [
        'precision mediump float;',
        'attribute vec3 aPosition;', 'attribute vec2 aSide;', 'attribute vec3 aMotion;', 'attribute float aHair;',
        'uniform float uYaw;', 'uniform float uPitch;', 'uniform float uRoll;', 'uniform vec2 uScale;', 'uniform vec4 uPose;',
        'uniform float uBlinkRight;', 'uniform float uShoulderShift;', 'uniform float uBrowBias;', 'uniform vec2 uLipCorners;',
        'uniform vec2 uHairSwing;',
        'varying vec2 vFront;', 'varying vec2 vSide;',
        'void main() {',
        '  float c = cos(uYaw); float s = sin(uYaw);',
        '  float blend = max(0.,uYaw) / 0.610865;',
        '  float right = step(.04,aPosition.x);',
        '  float blink = mix(uPose.x,uBlinkRight,right);',
        '  float brow = clamp(uPose.y + uBrowBias * (2.*right - 1.),0.,.60);',
        '  float faceMotion = dot(aMotion, vec3(blink,brow,uPose.z));',
        '  vec2 corner = vec2(mix(-.10,.156,right),-.1505);',
        '  faceMotion += mix(uLipCorners.x,uLipCorners.y,right) * (1. - smoothstep(.02,.077,length(aPosition.xy-corner)));',
        '  vec3 p = aPosition + vec3(0., faceMotion, 0.);',
        '  float head = smoothstep(-.75,-.37,aPosition.y);',
        '  float shoulders = 1. - smoothstep(-.95,-.60,aPosition.y);',
        '  p.xy += vec2(uShoulderShift, uPose.w) * shoulders;',
        '  vec3 q = vec3(c*p.x + s*p.z, p.y, c*p.z - s*p.x);',
        '  q.x += blend * (aSide.x - (.819152*aPosition.x + .573576*aPosition.z));',
        '  q.y += blend * (aSide.y - aPosition.y);',
        '  float pc = cos(uPitch); float ps = sin(uPitch);',
        '  q.y = (q.y+.53)*pc - q.z*ps - .53;',
        '  float rc = cos(uRoll); float rs = sin(uRoll);',
        '  vec2 pivot = vec2(.065,-.53);',
        '  vec2 headLocal = q.xy - pivot;',
        '  q.xy = vec2(rc*headLocal.x - rs*headLocal.y, rs*headLocal.x + rc*headLocal.y) + pivot;',
        '  q = mix(p,q,head);',
        '  q.xy += aHair * uHairSwing;',
        '  vFront = aPosition.xy * vec2(.5,-.5) + .5;',
        '  vSide = aSide * vec2(.5,-.5) + .5;',
        '  gl_Position = vec4(q.xy * uScale, -q.z * .38, 1.);',
        '}'
    ].join('\n');
    const fragmentSource = [
        'precision mediump float;',
        'uniform sampler2D uAtlas;', 'uniform float uMix;',
        'uniform vec4 uPose;', 'uniform vec4 uLips;',
        'uniform vec4 uSockets[4];', 'uniform vec4 uIrises[4];', 'uniform float uBlinkRight;', 'uniform float uBrowBias;',
        'uniform vec2 uGaze;', 'uniform float uIvory;',
        'varying vec2 vFront;', 'varying vec2 vSide;',
        'vec4 tile(vec2 uv, float column, float row) {',
        '  uv = clamp(uv, vec2(.003), vec2(.997));',
        '  return texture2D(uAtlas, (uv + vec2(column,row)) * vec2(.25,.5));',
        '}',
        'float region(vec2 uv, vec2 center, vec2 radius) {',
        '  return 1. - smoothstep(.48, 1., length((uv - center) / radius));',
        '}',
        'vec4 eyeBounds(vec4 socket, vec4 iris) {',
        '  return vec4((socket.x+socket.y)*.5,(iris.z+iris.w)*.5,(socket.y-socket.x)*.5,(iris.w-iris.z)*.5);',
        '}',
        'vec2 globeSample(vec2 uv, vec4 socket, vec4 iris, float blink) {',
        '  if (uv.x <= socket.x || uv.x >= socket.y || uv.y < iris.z-.004 || uv.y > iris.w+.004) return uv;',
        '  float span = socket.y-socket.x;',
        '  float t = (uv.x-socket.x)/span;',
        '  float center = mix(socket.z,socket.w,t);',
        '  float peak = clamp((iris.x-socket.x)/span,.24,.76);',
        '  float curve = pow(clamp(min(t/peak,(1.-t)/(1.-peak)),0.,1.),.58);',
        '  float middle = mix(socket.z,socket.w,peak);',
        '  float upper = center + (iris.z-middle)*curve;',
        '  float lower = center + (iris.w-middle)*curve;',
        '  float inner = smoothstep(.0004,.0031,min(uv.y-upper,lower-uv.y));',
        '  if (inner <= 0. || blink > .98) return uv;',
        '  float radius = span*.59;',
        '  vec2 xy = (uv-iris.xy)/radius;',
        '  float z = sqrt(max(.01,1.-dot(xy,xy)));',
        '  vec2 angle = uGaze / radius;',
        '  vec2 sc = sin(angle); vec2 cc = cos(angle);',
        '  vec2 offset = vec2(xy.x*cc.x + z*sc.x,xy.y*cc.y + (z*cc.x-xy.x*sc.x)*sc.y);',
        '  return mix(uv, iris.xy + offset*radius, inner*(1.-blink));',
        '}',
        'vec4 look(vec2 uv, float row, vec4 leftSocket, vec4 rightSocket, vec4 leftIris, vec4 rightIris, vec2 lips) {',
        '  vec4 leftEye = eyeBounds(leftSocket,leftIris);',
        '  vec4 rightEye = eyeBounds(rightSocket,rightIris);',
        '  vec2 mapped = uv.x < (leftSocket.y + rightSocket.x)*.5',
        '    ? globeSample(uv,leftSocket,leftIris,uPose.x) : globeSample(uv,rightSocket,rightIris,uBlinkRight);',
        '  vec4 c = tile(mapped, 0., row);',
        '  if (uPose.y+abs(uBrowBias) > .005) {',
        '    vec2 byEye = clamp(uPose.y + vec2(-uBrowBias,uBrowBias),0.,.60);',
        '    float brow = byEye.x * region(uv,leftEye.xy-vec2(0.,.049),vec2(.054,.026)) + byEye.y * region(uv,rightEye.xy-vec2(0.,.049),vec2(.054,.026));',
        '    c = mix(c, tile(uv,2.,row), brow);',
        '  }',
        '  float lid = uPose.x * region(uv,leftEye.xy,leftEye.zw*vec2(1.24,2.05)) + uBlinkRight * region(uv,rightEye.xy,rightEye.zw*vec2(1.24,2.05));',
        '  if (lid > .005) c = mix(c, tile(uv,1.,row), lid);',
        '  if (uPose.z > .005) c = mix(c, tile(uv,3.,row), uPose.z * region(uv,lips,vec2(.101,.042)));',
        '  if (uIvory > .5) {',
        '    float chroma = max(c.r,max(c.g,c.b)) - min(c.r,min(c.g,c.b));',
        '    float fabric = smoothstep(.78,.88,uv.y) * (1. - smoothstep(.035,.075,chroma));',
        '    float tone = clamp(dot(c.rgb, vec3(.21,.72,.07)) * 2.35 + .27,.0,.96);',
        '    c.rgb = mix(c.rgb, tone * vec3(1.,.945,.86), fabric);',
        '  }',
        '  return c;',
        '}',
        'void main() {',
        '  vec4 c;',
        '  if (uMix < .005) c = look(vFront,0.,uSockets[0],uSockets[1],uIrises[0],uIrises[1],uLips.xy);',
        '  else if (uMix > .995) c = look(vSide,1.,uSockets[2],uSockets[3],uIrises[2],uIrises[3],uLips.zw);',
        '  else {',
        '    vec4 a = look(vFront,0.,uSockets[0],uSockets[1],uIrises[0],uIrises[1],uLips.xy);',
        '    vec4 b = look(vSide,1.,uSockets[2],uSockets[3],uIrises[2],uIrises[3],uLips.zw);',
        '    float seam = region(vFront,vec2(.65,.65),vec2(.18,.28));',
        '    float blend = mix(uMix,smoothstep(.52,.98,uMix),seam) * (1. - .65*smoothstep(.72,.91,vFront.y)*(1.-uMix*uMix));',
        '    c = mix(vec4(a.rgb*a.a,a.a), vec4(b.rgb*b.a,b.a), blend);',
        '    c.rgb /= max(.01,c.a);',
        '  }',
        '  float shoulderEdge = smoothstep(.456,.5,abs(vFront.x-.5)) * smoothstep(.80,.91,vFront.y);',
        '  c.a *= (1. - shoulderEdge) * (1. - smoothstep(.91,1.,mix(vFront.y,vSide.y,uMix)));',
        '  if (c.a < .015) discard;',
        '  gl_FragColor = c;',
        '}'
    ].join('\n');

    let sequence = 0, pending = 0, loadTimer, pieces;
    let gl, resources, mesh;
    let frame = 0, nextFrame = 0, cadence = 0;
    let renderWidth = 0, renderHeight = 0;
    let lastFastFrame = 0, fastFrames = 0, lateFrames = 0, retryFastAt = 0;
    let playing = false, silent = false, started = 0, sceneRun = 0;
    let opened = false, visible = false, dialogueBusy = false, preview = false;
    let appearance, profile;
    let idleStarted = 0, gesture, previousGesture = -1, gazeTarget, blinkAt;
    let focusWeight = 0, lastMotion = 0, previousFrame = 0;
    let timing = [], draws = 0;
    const camera = {yaw:0, pitch:0, aimYaw:0, aimPitch:0, x:0, y:0, zoom:1, mode:'orbit'};
    const pointers = new Map();
    let drag, renderTime = 0, viewTime = 0;
    let hair = null;
    const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

    function bytes(base64) {
        const value = atob(base64);
        return Uint8Array.from(value, character => character.charCodeAt(0));
    }

    function shader(type, source) {
        const handle = gl.createShader(type);
        gl.shaderSource(handle, source);
        gl.compileShader(handle);
        if (!gl.getShaderParameter(handle, gl.COMPILE_STATUS)) {
            const message = gl.getShaderInfoLog(handle);
            gl.deleteShader(handle);
            throw new Error(message || 'Shader non disponibile');
        }
        return handle;
    }

    function upload(meshData, image) {
        if (!gl) gl = canvas.getContext('webgl', {
            alpha: true, antialias: false, depth: true, premultipliedAlpha: true, powerPreference: 'low-power'
        });
        if (!gl || gl.isContextLost()) throw new Error('WebGL non disponibile');
        const vertices = bytes(meshData.positions);
        const indices = bytes(meshData.indices);
        if (meshData.version !== 3 || vertices.length !== meshData.vertexCount * 18 ||
            indices.length !== meshData.indexCount * 2 || meshData.vertexCount > 6500 ||
            meshData.indexCount > 36000 || typeof meshData.speech !== 'string' ||
            meshData.sockets?.length !== 4 || meshData.irises?.length !== 4) {
            throw new Error('Geometria non valida');
        }

        const program = gl.createProgram();
        const vertexBuffer = gl.createBuffer();
        const indexBuffer = gl.createBuffer();
        const texture = gl.createTexture();
        resources = {program, vertexBuffer, indexBuffer, texture};
        let vertex, fragment;
        try {
            const precision = gl.getShaderPrecisionFormat(gl.FRAGMENT_SHADER, gl.HIGH_FLOAT)?.precision ? 'highp' : 'mediump';
            vertex = shader(gl.VERTEX_SHADER, vertexSource.replace('precision mediump', 'precision ' + precision));
            fragment = shader(gl.FRAGMENT_SHADER, fragmentSource.replace('precision mediump', 'precision ' + precision));
            gl.attachShader(program, vertex);
            gl.attachShader(program, fragment);
            gl.linkProgram(program);
            if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
        } finally {
            if (vertex) gl.deleteShader(vertex);
            if (fragment) gl.deleteShader(fragment);
        }

        gl.useProgram(program);
        gl.bindBuffer(gl.ARRAY_BUFFER, vertexBuffer);
        gl.bufferData(gl.ARRAY_BUFFER, vertices, gl.STATIC_DRAW);
        for (const [name, size, offset] of [['aPosition',3,0],['aSide',2,6],['aMotion',3,10],['aHair',1,16]]) {
            const attribute = gl.getAttribLocation(program, name);
            gl.enableVertexAttribArray(attribute);
            gl.vertexAttribPointer(attribute, size, gl.SHORT, true, 18, offset);
        }
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, indexBuffer);
        gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW);
        gl.activeTexture(gl.TEXTURE0);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
        for (const [parameter, value] of [[gl.TEXTURE_MIN_FILTER,gl.LINEAR],[gl.TEXTURE_MAG_FILTER,gl.LINEAR],
            [gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE],[gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE]]) {
            gl.texParameteri(gl.TEXTURE_2D, parameter, value);
        }
        const uniforms = {};
        for (const name of ['Yaw','Pitch','Roll','Scale','Pose','Atlas','Mix','Lips','Gaze','Ivory',
            'BlinkRight','ShoulderShift','BrowBias','LipCorners','HairSwing']) {
            uniforms[name] = gl.getUniformLocation(program, 'u' + name);
        }
        resources.uniforms = uniforms;
        gl.uniform1i(uniforms.Atlas, 0);
        gl.uniform4fv(gl.getUniformLocation(program,'uSockets[0]'), meshData.sockets.flat());
        gl.uniform4fv(gl.getUniformLocation(program,'uIrises[0]'), meshData.irises.flat());
        gl.uniform4fv(uniforms.Lips, meshData.lips.flat());
        gl.enable(gl.DEPTH_TEST);
        gl.enable(gl.BLEND);
        gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        canvas.dataset.renderer = 'webgl';
        canvas.dataset.triangles = String(meshData.indexCount / 3);
    }

    function release() {
        if (resources && gl && !gl.isContextLost()) {
            gl.deleteTexture(resources.texture);
            gl.deleteBuffer(resources.vertexBuffer);
            gl.deleteBuffer(resources.indexBuffer);
            gl.deleteProgram(resources.program);
        }
        resources = mesh = null;
    }

    function measureStage() {
        const width = stage.clientWidth, height = stage.clientHeight;
        const size = Math.round(Math.min(height * .85, width * 1.035));
        stage.style.setProperty('--portrait-size', size + 'px');
        renderWidth = renderHeight = Math.min(656, Math.round(size * Math.min(devicePixelRatio || 1, 1.4)));
        updateCameraTransform();
        requestDraw();
    }

    function hairSwing(yaw, pitch, roll) {
        if (!canMove() || !hair || renderTime - hair.at > 90) {
            hair = {at:renderTime, yaw, pitch, roll, x:0, y:0, vx:0, vy:0};
            return [0,0];
        }
        const dt = clamp((renderTime - hair.at) / 1000, .001, .034);
        const goalX = clamp((hair.yaw - yaw) * .00082 / dt + (hair.roll - roll) * .19 / dt,-.029,.029);
        const goalY = clamp((hair.pitch - pitch) * .18 / dt,-.017,.017);
        // Damped spring at the free ends only. Roots and the face carry zero weight.
        hair.vx += (98 * (goalX - hair.x) - 10.6 * hair.vx) * dt;
        hair.vy += (98 * (goalY - hair.y) - 10.6 * hair.vy) * dt;
        hair.x = clamp(hair.x + hair.vx * dt,-.032,.032);
        hair.y = clamp(hair.y + hair.vy * dt,-.020,.020);
        Object.assign(hair,{at:renderTime,yaw,pitch,roll});
        return [hair.x,hair.y];
    }

    function draw(pose, yaw, pitch, roll, gaze, blinkRight = 0, shoulders = 0, browBias = 0, cornerLift = 0) {
        const width = renderWidth, height = renderHeight;
        if (width < 1 || height < 1) return;
        if (canvas.width !== width || canvas.height !== height) {
            canvas.width = width;
            canvas.height = height;
            gl.viewport(0, 0, width, height);
        }
        const follow = 1 - .65 * clamp((Math.abs(camera.yaw) + 44 * Math.abs(camera.pitch)) / 22,0,1);
        yaw = clamp(camera.yaw + follow * yaw,-14,31);
        pitch = clamp(camera.pitch + follow * pitch,-.176,.176);
        const radians = yaw * Math.PI / 180;
        const view = Math.max(0, yaw) / maxAngle;
        const ratio = width / height;
        const {uniforms} = resources;
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        gl.uniform1f(uniforms.Yaw, radians);
        gl.uniform1f(uniforms.Pitch, pitch);
        gl.uniform1f(uniforms.Roll, roll);
        gl.uniform2f(uniforms.Scale, .97 / Math.max(1, ratio), .97 * Math.min(1, ratio));
        gl.uniform4fv(uniforms.Pose, pose);
        gl.uniform2fv(uniforms.Gaze, gaze);
        gl.uniform1f(uniforms.BlinkRight, blinkRight);
        gl.uniform1f(uniforms.ShoulderShift, shoulders);
        gl.uniform1f(uniforms.BrowBias, browBias);
        gl.uniform2f(uniforms.LipCorners, cornerLift * .76, cornerLift);
        gl.uniform2fv(uniforms.HairSwing, hairSwing(yaw, pitch, roll));
        gl.uniform1f(uniforms.Ivory, appearance?.outfit === 'ivory' ? 1 : 0);
        gl.uniform1f(uniforms.Mix, view * view * (3 - 2 * view));
        gl.drawElements(gl.TRIANGLES, mesh.indexCount, gl.UNSIGNED_SHORT, 0);
        draws++;
    }

    function setPhase(value) {
        if (phaseLabel.textContent !== value) phaseLabel.textContent = value;
        if (phaseLabel.hidden !== !value) phaseLabel.hidden = !value;
    }

    function stopScene() {
        if (!playing) return;
        sceneRun++;
        audio.pause();
        playing = false;
        previousFrame = 0;
        element('play').textContent = 'Riproduci scena';
        setPhase(dialogueBusy ? 'Riflette' : '');
    }

    function active() {
        return opened && resources && visible && !document.hidden && !card.hidden;
    }

    function canMove() {
        return appearance?.motion !== false && !reduced.matches;
    }

    function stopMotion() {
        cancelAnimationFrame(frame);
        frame = idleStarted = 0;
        cadence = 0;
        lastFastFrame = fastFrames = lateFrames = 0;
        hair = null;
        viewTime = 0;
        clearCameraPointers();
        stopScene();
    }

    function pulse(time, length) {
        const progress = Math.max(0, Math.min(1, time / length));
        return Math.sin(Math.PI * progress) ** 2;
    }

    // Signed yaw, pitch, roll, shoulder shift and brow lift. Their targets
    // vary independently of the quick eye movements and of breathing.
    const gestures = [
        [12, .026, .016, .012, .05],
        [-9, -.017, -.030, -.006, .13],
        [2, -.093, .009, 0, 0],
        [-2, .022, .070, -.013, .11],
        [3, .014, -.041, .037, 0],
        [-4, .093, -.014, 0, .02],
    ];
    const gesturePools = {care:[0,1,2,2,3,4,5], exploration:[0,1,2,3,5], neutral:[0,1,2,3,4,5], thinking:[2,3,5]};
    const gazeDirections = [[0,0],[-.0047,.0012],[.0047,-.0018],[-.0025,.003],[.0026,-.0028],[.004,.0017]];

    function pickDistinct(items, previous) {
        const choices = items.filter(value => value !== previous);
        return choices[Math.floor(Math.random() * choices.length)];
    }

    function planGesture(now, context, initial = false) {
        const choices = gesturePools[context] || gesturePools.neutral;
        previousGesture = pickDistinct(choices, previousGesture);
        const [yaw, pitch, roll, shoulders, brow] = gestures[previousGesture];
        const gain = (.78 + Math.random() * .24) * (profile === 'care' ? .83 : 1);
        const wait = initial ? 650 : context === 'exploration' ? 660 : 1200;
        const at = now + wait + Math.random() * (initial ? 440 : 2400);
        return {at, duration:(previousGesture === 2 ? 940 : 1700) + Math.random() * 1150,
            yaw:yaw*gain, pitch:pitch*gain, roll:roll*gain, shoulders:shoulders*gain, brow:brow*gain};
    }

    function planGaze(now, prior, initial = false) {
        const index = pickDistinct([0,1,2,3,4,5], prior.index);
        const at = now + (initial ? 230 : 150) + Math.random() * 540;
        return {index, from:gazeDirections[prior.index], at,
            duration:145 + Math.random()*85, until:at + 650 + Math.random()*1300};
    }

    function renderMovement(now, focus, mouth) {
        if (!idleStarted) {
            idleStarted = lastMotion = now;
            focusWeight = 0;
            gesture = planGesture(now, profile, true);
            gazeTarget = planGaze(now, {index:0}, true);
            blinkAt = now + 900 + Math.random() * 1400;
        }
        const context = focus > .05 ? 'thinking' : profile;
        if (now > gesture.at + gesture.duration) gesture = planGesture(now, context);
        if (now > gazeTarget.until) gazeTarget = planGaze(now, gazeTarget);
        if (now > blinkAt + 190) blinkAt = now + 2200 + Math.random() * 3500;
        const strength = pulse(now - gesture.at, gesture.duration);
        const elapsed = (now - idleStarted) / 1000;
        const breath = Math.sin(elapsed * (profile === 'care' ? 1.03 : 1.16)) * .015 + Math.sin(elapsed * 2.15) * .0025;
        const breathShift = Math.sin(elapsed * .58) * .0035;
        focusWeight += (focus - focusWeight) * (1 - Math.exp(-(now - lastMotion) / 320));
        lastMotion = now;
        const ease = Math.max(0, Math.min(1, (now - gazeTarget.at) / gazeTarget.duration));
        const progress = ease * ease * (3 - 2 * ease);
        const target = gazeDirections[gazeTarget.index];
        const eyes = target.map((axis, i) => (gazeTarget.from[i] + (axis - gazeTarget.from[i]) * progress) * (1 - .7 * focusWeight));
        const headWeight = strength * (1 - .32 * focusWeight);
        const blink = pulse(now - blinkAt, 155);
        const otherBlink = pulse(now - blinkAt - 13, 160);
        const asymmetry = Math.sign(gesture.roll) * gesture.brow * strength * .64;
        const lipEase = (profile === 'care' ? .010 : .005) * strength * (1 - Math.max(mouth, focusWeight));
        const pitch = Math.max(-.105, Math.min(.10, gesture.pitch * headWeight - .05 * focusWeight));
        draw([blink, Math.min(.58, focusWeight + gesture.brow * strength), mouth, breath],
            gesture.yaw * headWeight + .9, pitch,
            gesture.roll * headWeight, eyes, otherBlink, breathShift + gesture.shoulders * strength, asymmetry, lipEase);
    }

    function targetCadence(now, moving) {
        if (pointers.size || cameraTurning()) return now < retryFastAt ? 30 : 60;
        if (!moving) return 12;
        const turning = idleStarted && now >= gesture.at - 80 && now <= gesture.at + gesture.duration;
        const scanning = idleStarted && now >= gazeTarget.at - 70 && now <= gazeTarget.at + gazeTarget.duration;
        const blinkingSoon = idleStarted && Math.abs(now - blinkAt - 60) < 150;
        return now >= retryFastAt && (playing || turning || scanning || blinkingSoon || dialogueBusy) ? 60 : 30;
    }

    function measureFastFrames(now) {
        if (lastFastFrame) {
            fastFrames++;
            if (now - lastFastFrame > 23) lateFrames++;
            if (fastFrames >= 36) {
                if (lateFrames >= 10) retryFastAt = now + 8000;
                fastFrames = lateFrames = 0;
            }
        }
        lastFastFrame = now;
    }

    function tick(now) {
        frame = 0;
        if (!active()) return;
        const moving = canMove();
        const target = targetCadence(now, moving);
        if (cadence !== target) {
            cadence = target;
            nextFrame = lastFastFrame = fastFrames = lateFrames = 0;
        }
        const interval = 1000 / cadence;
        if (now + .7 < nextFrame) {
            frame = requestAnimationFrame(tick);
            return;
        }
        nextFrame = nextFrame > 0 && now - nextFrame < 2 * interval ? nextFrame + interval : now + interval;
        if (cadence === 60) measureFastFrames(now);
        renderTime = now;
        settleCamera(now);
        const seconds = playing && !silent && audio.currentTime > .02 ? audio.currentTime : (now - started) / 1000;
        if (playing && (seconds >= mesh.speech.length / 30 || (!silent && audio.ended))) stopScene();
        const speaking = playing && seconds >= 1.4;
        const sample = Math.min(mesh.speech.length - 1, seconds * 30);
        const index = Math.floor(sample);
        const mouth = speaking ? (mesh.speech[index] * (1 - (sample - index))
            + mesh.speech[Math.min(mesh.speech.length - 1, index + 1)] * (sample - index)) / 9 : 0;
        const focusFactor = profile === 'care' ? .24 : profile === 'exploration' ? .52 : .39;
        const focus = playing ? pulse((seconds - .45) * 1000, 950) * focusFactor : dialogueBusy ? focusFactor : 0;
        setPhase(playing ? (seconds < .52 ? 'In ascolto' : speaking ? 'Risponde' : 'Riflette') : dialogueBusy ? 'Riflette' : '');
        if (playing) {
            if (previousFrame > 0 && timing.length < 600) timing.push(now - previousFrame);
            previousFrame = now;
        }
        if (moving) renderMovement(now, focus, mouth);
        else {
            const resized = canvas.width !== renderWidth || canvas.height !== renderHeight;
            if (!playing || idleStarted || resized || !draws) draw([0,0,0,0], 0, 0, 0, [0,0]);
            idleStarted = 0;
        }
        if (playing || moving || cameraTurning()) frame = requestAnimationFrame(tick);
    }

    function requestDraw() {
        if (active() && !frame) {
            nextFrame = 0;
            frame = requestAnimationFrame(tick);
        }
    }

    function cameraTurning() {
        return Math.abs(camera.aimYaw - camera.yaw) > .04 || Math.abs(camera.aimPitch - camera.pitch) > .0008;
    }

    function settleCamera(now) {
        const ease = reduced.matches ? 1 : 1 - Math.exp(-clamp(now - viewTime, 12, 40) / 56);
        viewTime = now;
        camera.yaw += (camera.aimYaw - camera.yaw) * ease;
        camera.pitch += (camera.aimPitch - camera.pitch) * ease;
        if (!cameraTurning()) {
            camera.yaw = camera.aimYaw;
            camera.pitch = camera.aimPitch;
        }
    }

    function updateCameraTransform() {
        camera.x = clamp(camera.x, -stage.clientWidth * .40, stage.clientWidth * .40);
        camera.y = clamp(camera.y, -stage.clientHeight * .32, stage.clientHeight * .32);
        stage.style.setProperty('--portrait-x', camera.x.toFixed(2) + 'px');
        stage.style.setProperty('--portrait-y', camera.y.toFixed(2) + 'px');
        stage.style.setProperty('--portrait-zoom', camera.zoom.toFixed(4));
    }

    function zoomAt(newZoom, x = 0, y = 0, prior = camera) {
        const zoom = clamp(newZoom, .72, 2.20);
        const scale = zoom / prior.zoom;
        camera.x = x - (x - prior.x) * scale;
        camera.y = y - (y - prior.y) * scale;
        camera.zoom = zoom;
        updateCameraTransform();
    }

    function rotateTo(yaw, pitch) {
        camera.aimYaw = clamp(yaw,-13,27);
        camera.aimPitch = clamp(pitch,-.148,.148);
        requestDraw();
    }

    function menuOpen(expanded) {
        element('camera-tools').hidden = !expanded;
        element('camera-toggle').setAttribute('aria-expanded',String(expanded));
    }

    function setCameraMode(mode) {
        camera.mode = mode;
        for (const button of element('camera-tools').querySelectorAll('[aria-pressed]')) {
            button.setAttribute('aria-pressed',String(button.dataset.camera === mode));
        }
    }

    function updateCameraControls() {
        const available = Boolean(resources && !preview);
        element('camera').hidden = !available;
        stage.toggleAttribute('data-camera',available);
        if (available) stage.setAttribute('tabindex','0');
        else {
            stage.removeAttribute('tabindex');
            menuOpen(false);
            clearCameraPointers();
        }
    }

    function pointerShape() {
        const [one,two] = pointers.values();
        if (!two) return {x:one.x,y:one.y,distance:0};
        return {x:(one.x+two.x)*.5,y:(one.y+two.y)*.5,distance:Math.hypot(one.x-two.x,one.y-two.y)};
    }

    function beginDrag() {
        drag = pointers.size ? {...pointerShape(), camera:{...camera}} : null;
        stage.toggleAttribute('data-dragging',Boolean(drag));
    }

    function clearCameraPointers() {
        for (const id of pointers.keys()) {
            if (stage.hasPointerCapture(id)) stage.releasePointerCapture(id);
        }
        pointers.clear();
        beginDrag();
    }

    stage.addEventListener('pointerdown', event => {
        if (!active() || preview || event.button !== 0 || pointers.size >= 2) return;
        pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
        stage.setPointerCapture(event.pointerId);
        beginDrag();
    });
    stage.addEventListener('pointermove', event => {
        if (!pointers.has(event.pointerId) || !drag) return;
        pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
        const {x,y,distance} = pointerShape();
        const prior = drag.camera;
        if (pointers.size === 2) {
            if (drag.distance < 8) {
                if (distance >= 8) beginDrag();
                return;
            }
            const rect = stage.getBoundingClientRect();
            zoomAt(prior.zoom * distance / drag.distance, drag.x - rect.left - rect.width*.5,
                drag.y - rect.top - rect.height*.5, prior);
            camera.x += x - drag.x;
            camera.y += y - drag.y;
            updateCameraTransform();
        } else if (camera.mode === 'pan' || event.shiftKey) {
            camera.x = prior.x + x - drag.x;
            camera.y = prior.y + y - drag.y;
            updateCameraTransform();
        } else {
            rotateTo(prior.aimYaw + (x-drag.x)*.13,prior.aimPitch - (y-drag.y)*.0023);
        }
    });
    for (const name of ['pointerup','pointercancel','lostpointercapture']) {
        stage.addEventListener(name,event => { if (pointers.delete(event.pointerId)) beginDrag(); });
    }
    stage.addEventListener('wheel',event => {
        if (!active() || preview) return;
        event.preventDefault();
        const rect = stage.getBoundingClientRect();
        const delta = event.deltaY * (event.deltaMode === 1 ? 18 : event.deltaMode === 2 ? rect.height : 1);
        zoomAt(camera.zoom * Math.exp(-clamp(delta,-120,120)*.004),
            event.clientX - rect.left - rect.width*.5, event.clientY - rect.top - rect.height*.5);
    },{passive:false});

    function resetCamera() {
        Object.assign(camera,{x:0,y:0,zoom:1});
        rotateTo(0,0);
        updateCameraTransform();
    }

    stage.addEventListener('keydown',event => {
        if (!active() || preview) return;
        const arrow = {ArrowLeft:[-1,0], ArrowRight:[1,0], ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];
        if (arrow) {
            const [x,y] = arrow;
            if (event.shiftKey || camera.mode === 'pan') {
                camera.x += x * 24;
                camera.y += y * 24;
                updateCameraTransform();
            } else rotateTo(camera.aimYaw+x*5,camera.aimPitch-y*.036);
        } else if (event.key === '+' || event.key === '=') zoomAt(camera.zoom * 1.18);
        else if (event.key === '-') zoomAt(camera.zoom / 1.18);
        else if (event.key === '0' || event.key === 'Home') resetCamera();
        else return;
        event.preventDefault();
    });
    element('camera-toggle').addEventListener('click',() => menuOpen(element('camera-tools').hidden));
    element('camera-tools').addEventListener('click',event => {
        const action = event.target.closest('button')?.dataset.camera;
        if (action === 'in') zoomAt(camera.zoom * 1.18);
        else if (action === 'out') zoomAt(camera.zoom / 1.18);
        else if (action === 'reset') resetCamera();
        else if (action === 'pan' || action === 'orbit') setCameraMode(action);
    });

    function fail() {
        stopMotion();
        clearTimeout(loadTimer);
        pending = 0;
        pieces = null;
        release();
        updateCameraControls();
        element('status').textContent = '';
        element('controls').hidden = phaseLabel.hidden = canvas.hidden = true;
        canvas.dataset.renderer = 'fallback';
        fallback.hidden = false;
        window.personalityPortrait.show(appearance, profile);
    }

    function acceptAssets(token) {
        const payload = pieces;
        pieces = null;
        const image = new Image();
        image.onload = () => {
            if (pending !== token || !opened) return;
            try {
                const data = JSON.parse(new TextDecoder().decode(bytes(payload.mesh)));
                upload(data, image);
                mesh = {indexCount: data.indexCount, speech: data.speech};
                audio.src = 'data:audio/mpeg;base64,' + payload.voice;
                pending = 0;
                clearTimeout(loadTimer);
                canvas.hidden = false;
                element('controls').hidden = !preview;
                updateCameraControls();
                element('status').textContent = '';
                measureStage();
            } catch (error) {
                console.warn('ALLMA: ' + error.message);
                fail();
            }
        };
        image.onerror = () => { if (pending === token) fail(); };
        image.src = 'data:image/webp;base64,' + payload.texture;
    }

    window.receiveIdentity3DAsset = payload => {
        if (!pending || payload?.request !== pending || !pieces || !opened) return;
        if (payload.name === 'unavailable') {
            fail();
            return;
        }
        if (!['mesh','texture','voice'].includes(payload.name) || typeof payload.data !== 'string') return;
        pieces[payload.name] = payload.data;
        if (pieces.mesh && pieces.texture && pieces.voice) acceptAssets(pending);
    };

    function setProfile(mode, wardrobe) {
        profile = mode;
        appearance = wardrobe;
        card.dataset.accent = appearance?.accent || 'amber';
        if (!fallback.hidden) window.personalityPortrait.show(appearance, profile);
        requestDraw();
    }

    function show(mode, wardrobe) {
        setProfile(mode, wardrobe);
        if (opened) return;
        opened = true;
        draws = 0;
        retryFastAt = 0;
        element('status').textContent = 'Caricamento del ritratto…';
        if (!window.pyBridge) {
            fail();
            return;
        }
        pending = ++sequence;
        pieces = {};
        loadTimer = setTimeout(fail, 12000);
        try {
            window.pyBridge.postMessage(JSON.stringify({type:'action', action:'identity_3d_assets', request:pending}));
        } catch (_) {
            fail();
        }
    }

    function close() {
        if (!opened) return;
        opened = false;
        clearTimeout(loadTimer);
        stopMotion();
        pending = 0;
        pieces = null;
        release();
        updateCameraControls();
        Object.assign(camera,{yaw:0,pitch:0});
        setCameraMode('orbit');
        resetCamera();
        canvas.hidden = phaseLabel.hidden = element('controls').hidden = fallback.hidden = true;
        window.personalityPortrait.close();
        if (audio.hasAttribute('src')) {
            audio.removeAttribute('src');
            audio.load();
        }
    }

    function startScene() {
        if (!preview) return;
        if (playing) {
            stopScene();
            requestDraw();
            return;
        }
        if (!opened || !resources || document.hidden) return;
        timing = [];
        previousFrame = 0;
        started = performance.now();
        playing = true;
        silent = false;
        const run = ++sceneRun;
        audio.currentTime = 0;
        audio.muted = !element('audio').checked;
        audio.play().catch(() => {
            if (run !== sceneRun) return;
            silent = true;
            started = performance.now();
        });
        element('play').textContent = 'Ferma scena';
        requestDraw();
    }

    element('play').addEventListener('click',startScene);
    element('audio').addEventListener('change',event => { audio.muted = !event.target.checked; });
    canvas.addEventListener('webglcontextlost',event => {
        event.preventDefault();
        if (opened) fail();
    });
    canvas.addEventListener('webglcontextrestored',() => {
        if (!opened) return;
        close();
        show(profile, appearance);
    });
    new IntersectionObserver(([entry]) => {
        visible = entry.isIntersecting && entry.intersectionRatio >= .12;
        if (visible) requestDraw();
        else stopMotion();
    }, {threshold:.12}).observe(stage);
    new ResizeObserver(measureStage).observe(stage);
    window.addEventListener('resize',measureStage);
    document.addEventListener('visibilitychange',() => {
        if (document.hidden) stopMotion();
        else requestDraw();
    });
    reduced.addEventListener('change', requestDraw);

    window.identity3d = {show, close, setProfile, setPreview(enabled) {
        preview = enabled;
        element('controls').hidden = !preview || !resources;
        updateCameraControls();
        if (!preview) stopScene();
    }, setThinking(busy) {
        dialogueBusy = busy;
        requestDraw();
    }, metrics() {
        const sorted = timing.slice().sort((a,b) => a-b);
        return {draws, cadence, frames:sorted.length,
            fps:sorted.length ? 1000 * sorted.length / sorted.reduce((sum, value) => sum + value, 0) : null,
            p95Ms:sorted.length ? sorted[Math.ceil(.95 * sorted.length) - 1] : null,
            renderer:canvas.dataset.renderer || null};
    }};
})();
