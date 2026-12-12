"""2D local-contrast warning candidate proposals. Not a trained detector."""
import numpy as np
from scipy import ndimage


def foreground(image):
    rgb=np.asarray(image,dtype=np.float32)
    peak=rgb.max(axis=2)
    chroma=peak-rgb.min(axis=2)
    local=ndimage.gaussian_filter(peak,sigma=5.5)
    contrast=peak-local
    return ((chroma>32)&(peak>88)) | ((peak>110)&(contrast>36))


def connected_regions(image):
    mask=foreground(image)
    # Join strokes of a symbol in both axes, while keeping spatially separate icons.
    radius=max(2,min(5,round(min(image.size)*.018)))
    yy,xx=np.mgrid[-radius:radius+1,-radius:radius+1]
    joined=ndimage.binary_dilation(mask,structure=xx**2+yy**2<=radius**2)
    components,count=ndimage.label(joined,np.ones((3,3)))
    result=[]
    for n,slices in enumerate(ndimage.find_objects(components),1):
        if slices is None:
            continue
        within=(components[slices]==n)&mask[slices]
        y,x=np.nonzero(within)
        if y.size<20:
            continue
        x0,y0=int(x.min()+slices[1].start),int(y.min()+slices[0].start)
        x1,y1=int(x.max()+slices[1].start+1),int(y.max()+slices[0].start+1)
        w,h=x1-x0,y1-y0
        density=y.size/(w*h)
        if min(w,h)<12 or max(w/h,h/w)>4 or density>.77 or w*h>image.width*image.height*.64:
            continue
        result.append((x0,y0,x1,y1))
    return sorted(result,key=lambda b:(b[1],b[0]))[:12]


def color_with_neutral(image, box):
    patch=image.crop(box)
    pixels=np.asarray(patch,dtype=np.float32)
    selected=foreground(patch)
    if selected.sum()<12:
        return "unknown"
    r,g,b=np.median(pixels[selected],axis=0)
    if max(r,g,b)-min(r,g,b)<42 and max(r,g,b)>130:
        return "white"
    if r>1.4*b and g<.47*r:
        return "red"
    # Amber markings include bright yellow, where red and green are both high.
    if r>1.35*b and g>1.2*b and r>=.88*g:
        return "amber"
    if g>1.25*r and g>1.15*b:
        return "green"
    return "unknown"

