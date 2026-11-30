"""Bake an offline view-dependent bust from ALLMA's eight RGBA reference poses.

Input landmarks are measured once, on the generated reference art, using the
MediaPipe Face Landmarker task. The Android app only ships the baked mesh and
color atlas. It never performs face detection, needs a camera, or loads an ML
model for the portrait. This first surface covers the two authored views.
"""
import argparse
import base64
import json
import math
from pathlib import Path
import wave

import numpy as np
from PIL import Image
from scipy.interpolate import LinearNDInterpolator, RBFInterpolator


def contour(texture, height):
    row = texture[min(round(height * texture.shape[0]), texture.shape[0] - 1)]
    foreground = np.flatnonzero(row > 96)
    if not len(foreground):
        raise ValueError(f'Empty silhouette scan at {height:.3f}')
    return np.array([foreground[0], foreground[-1]]) / (len(row) - 1)


def output_mesh(image, landmarks, resolution=73):
    width, height = image.size
    tile = height // 2
    image = image.resize((tile * 4, tile * 2), Image.Resampling.LANCZOS)
    alpha = np.asarray(image)[:, :tile, 3]
    front, side = landmarks[0], landmarks[4]
    front_face = front[:468, :2]
    side_face = side[:468, :2]
    controls = list(front_face)
    # Facial depth is preserved from the reference landmark estimates. The
    # surrounding hair, neck and shoulders are shaped with silhouette anchors.
    z = -.035 - (front[:468, 2] - np.median(front[[234,454], 2])) * 1.9
    values = [(*row, depth) for row, depth in zip(side_face, z)]
    # Match the visible hair beside the foreshortened cheek and the skin below
    # the jaw, where relying on face landmarks alone folds the texture.
    seam = (
        ((.715, .464), (.737, .448), -.135),
        ((.689, .553), (.722, .533), -.111),
        ((.651, .636), (.699, .622), -.086),
        ((.437, .696), (.527, .700), -.043),
        ((.516, .706), (.599, .705), -.018),
        ((.590, .709), (.630, .703), -.025),
        ((.639, .706), (.666, .697), -.054),
        ((.437, .774), (.487, .784), -.018),
        ((.525, .778), (.580, .784), .016),
        ((.643, .773), (.662, .778), -.041),
        ((.441, .816), (.486, .831), -.032),
        ((.526, .842), (.566, .848), .006),
        ((.658, .815), (.667, .813), -.033),
        ((.748, .851), (.751, .854), -.069),
    )
    for point, match, depth in seam:
        controls.append(point)
        values.append((*match, depth))
    for y in np.linspace(.003, .995, 35):
        f_left, f_right = contour(alpha[:tile], y)
        s_left, s_right = contour(alpha[tile:], y)
        for start, end in ((f_left, s_left), (f_right, s_right)):
            controls.append((start, y))
            circumference = -.19 if y < .72 else -.145
            values.append((end, y, circumference))
        for x in (-.04, 1.04):
            controls.append((x, y))
            values.append((x, y, -.22))
    controls.extend(((-.04, -.05), (1.04, -.05), (-.04, 1.05), (1.04, 1.05)))
    values.extend(((-.04, -.05, -.18), (1.04, -.05, -.18),
                   (-.04, 1.05, -.15), (1.04, 1.05, -.15)))
    coordinates = np.linspace(0, 1, resolution)
    u, v = np.meshgrid(coordinates, coordinates)
    grid = np.column_stack((u.ravel(), v.ravel()))
    control_xy = np.asarray(controls)
    neutral = np.column_stack((control_xy, np.zeros(len(controls))))
    # Fit the displacement with a smooth surface so adjacent triangles do not
    # fold over each other in the intermediate views. Keep the manual seams
    # tighter than the estimated landmarks.
    smoothing = np.full(len(controls), .006)
    smoothing[len(front_face):] = .003
    displacement = RBFInterpolator(control_xy, np.asarray(values) - neutral, smoothing=smoothing)(grid)
    side_u, side_v = (grid + displacement[:, :2]).T
    depth = displacement[:, 2]
    if not np.isfinite(depth).all() or np.ptp(depth) < .15:
        raise ValueError('Degenerate depth or view fit')

    def motion(frame, indexes):
        delta = landmarks[frame, :468, 1] - front[:468, 1]
        values = np.zeros(468)
        values[indexes] = delta[indexes]
        extended = np.concatenate((values, np.zeros(len(controls) - len(values))))
        return LinearNDInterpolator(np.array(controls), extended)(grid)

    eyelids = [33, 160, 159, 158, 133, 153, 145, 144, 263, 387, 386, 385, 362, 380, 374, 373]
    brows = [70, 63, 105, 66, 107, 336, 296, 334, 293, 300]
    lower_face = [13, 14, 0, 17, 37, 267, 61, 291, 84, 314, 152, 175, 199, 200, 148, 377]
    eye_points = [(33,133,159,145,468), (362,263,386,374,473)]
    # The blink texture supplies the full closure. Use less vertex travel so
    # the densely spaced eyelids never pass through neighboring polygons.
    blink = motion(1, eyelids) * .42
    concentration, speech = motion(2, brows), motion(3, lower_face)
    # Keep any interpolated brow/lip motion out of the bridge and tip of the
    # nose, including the empty region between the two independent sockets.
    nose = (abs(grid[:,0] - front[1,0]) < .045) & (grid[:,1] > .373) & (grid[:,1] < .542)
    blink[nose] = concentration[nose] = speech[nose] = 0
    # Roots stay attached. The longer locks around the sides gain more travel
    # toward their tips, with smooth boundaries where hair meets face or cloth.
    def ramp(value, low, high):
        weight = np.clip((value - low) / (high - low), 0, 1)
        return weight * weight * (3 - 2 * weight)

    x, y = grid.T
    levels = [.44, .58, .72, .84, 1.]
    hair = np.zeros(len(grid))
    for inner, outer in (([.37,.365,.386,.428,.405], [.245,.207,.151,.09,.103]),
                         ([.666,.645,.638,.66,.678], [.758,.80,.855,.89,.897])):
        edge_a = np.interp(y, levels, inner)
        edge_b = np.interp(y, levels, outer)
        low, high = np.minimum(edge_a, edge_b), np.maximum(edge_a, edge_b)
        hair += ramp(x, low, low + .052) * (1 - ramp(x, high - .06, high))
    hair *= ramp(y, .455, .835) * (1 - ramp(y, .91, .997))
    hair[nose] = 0
    packed = np.column_stack((grid[:, 0] * 2 - 1, 1 - grid[:, 1] * 2, depth,
                              side_u * 2 - 1, 1 - side_v * 2, blink * -2, concentration * -2, speech * -2, hair))
    if not np.isfinite(packed).all():
        raise ValueError('Non-finite vertex data')
    packed = np.rint(packed.clip(-1, 1) * 32767).astype('<i2')
    indices = []
    for row in range(resolution - 1):
        for column in range(resolution - 1):
            a = row * resolution + column
            b, c, d = a + 1, a + resolution, a + resolution + 1
            indices.extend((a, c, b, b, c, d))
    triangles = np.asarray(indices, dtype='<u2')

    sockets = []
    irises = []
    lips = []
    for row in (front, side):
        for left, right, upper, lower, center in eye_points:
            sockets.append(row[[left,right,left,right],[0,0,1,1]].round(5).tolist())
            irises.append(row[[center,center,upper,lower],[0,1,1,1]].round(5).tolist())
        lips.append(row[[61, 291, 13, 14], :2].mean(axis=0).round(4).tolist())
    data = {
        'version': 3, 'vertexCount': len(packed), 'indexCount': len(triangles),
        'sockets': sockets, 'irises': irises, 'lips': lips,
        'positions': base64.b64encode(packed).decode('ascii'),
        'indices': base64.b64encode(triangles).decode('ascii'),
    }
    return image, data


def speech_envelope(path):
    """Low-rate mouth motion from the authored example, including its silence."""
    with wave.open(str(path), 'rb') as source:
        if source.getnchannels() != 1 or source.getsampwidth() != 2:
            raise ValueError('Expected a mono 16-bit reference track')
        rate = source.getframerate()
        frames = np.frombuffer(source.readframes(source.getnframes()), dtype='<i2').astype(float)
    hop = rate / 30
    rms = [math.sqrt(np.mean(chunk ** 2)) for i in range(math.ceil(len(frames) / hop))
           if len(chunk := frames[round(i * hop):round((i + 1) * hop)])]
    level = np.percentile(rms, 87)
    if level <= 0:
        raise ValueError('The reference track is silent')
    values = np.clip(np.maximum(0, np.array(rms) / level - .035) ** .68, 0, 1)
    return ''.join(str(value) for value in np.rint(values * 9).astype(int))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('portrait', type=Path)
    parser.add_argument('landmarks', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('speech_wave', type=Path)
    args = parser.parse_args()
    rgba = Image.open(args.portrait).convert('RGBA')
    if rgba.getchannel('A').getextrema()[0] == 255:
        raise ValueError('The front and side silhouette atlas must include an alpha channel')
    texture, data = output_mesh(rgba, np.load(args.landmarks, allow_pickle=False))
    data['speech'] = speech_envelope(args.speech_wave)
    args.destination.mkdir(parents=True, exist_ok=True)
    texture.save(args.destination / 'texture.webp', 'WEBP', quality=87, method=6)
    (args.destination / 'mesh.json').write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')
    print(data['vertexCount'], 'vertices and', data['indexCount'] // 3, 'triangles')


if __name__ == '__main__':
    main()
