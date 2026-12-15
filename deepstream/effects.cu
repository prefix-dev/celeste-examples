// Each thread samples one output pixel. The input is packed RGBA from DeepStream.
__device__ float brightness(uchar4 p) {
    return (0.299f*p.x + 0.587f*p.y + 0.114f*p.z) / 255.f;
}

extern "C" __global__ void render(const uchar4 *src, uchar4 *dst, int w, int h,
                                 int mode, float mix, float zoom, int mirror) {
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= w || y >= h) return;

    float u = ((mirror ? w-1-x : x) - (w-1)*0.5f) / zoom;
    float v = (y - (h-1)*0.5f) / zoom;
    if (mode == 3) { // Fold the view into twelve mirrored wedges.
        float angle = fabsf(remainderf(atan2f(v, u), 1.04719755f));
        float r = hypotf(u, v);
        u += mix * (r*cosf(angle) - u);
        v += mix * (r*sinf(angle) - v);
    }
    int sx = min(w-1, max(0, __float2int_rn(u + (w-1)*0.5f)));
    int sy = min(h-1, max(0, __float2int_rn(v + (h-1)*0.5f)));
    if (mode == 4) {
        int block = 1 + (int)(mix * 39);
        sx = sx / block * block;
        sy = sy / block * block;
    }
    uchar4 p = src[sy*w + sx];
    float l = brightness(p);
    if (mode == 1) { // Color horizontal and vertical edges differently.
        float dx = fabsf(l - brightness(src[sy*w + min(sx+2, w-1)]));
        float dy = fabsf(l - brightness(src[min(sy+2, h-1)*w + sx]));
        p.x += mix * (255.f*__saturatef(dx*7) - p.x);
        p.y += mix * (255.f*__saturatef(dy*7) - p.y);
        p.z += mix * (255.f*__saturatef((dx+dy)*9) - p.z);
    } else if (mode == 2) { // False color from luminance.
        p.x += mix * (255.f*__saturatef(3*l-0.45f) - p.x);
        p.y += mix * (255.f*__saturatef(3*l-1.5f) - p.y);
        p.z += mix * (255.f*__saturatef(1.f-fabsf(4*l-1)) - p.z);
    }
    dst[y*w+x] = p;
}
