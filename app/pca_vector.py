"""Export PCA's existing SVG primitives as PDF paths and embedded text."""
import io
import re
from xml.etree import ElementTree as ET


def finish_svg(svg, dpi, base, title, groups):
    from app.paper_style import current, size
    root=ET.fromstring(svg); style=current()
    for node in root:
        kind=node.tag.rsplit('}',1)[-1]
        if kind=='text':
            value=node.text or ''
            role=('tick' if node.get('class')=='tick' else 'axis' if value.startswith(('PC1','PC2')) else
                  'title' if value==title else 'legend' if value in groups else 'label')
            font=size(role,base)*dpi/72
            family=style['paper_font'] if style else 'Arial'
            node.set('style',f'font-size:{font:g}px;font-family:{family},Microsoft YaHei,sans-serif')
        if style and node.get('class')=='axis': node.set('style',f'stroke-width:{style["paper_line_width"]*dpi/72:g}px')
    ET.register_namespace('','http://www.w3.org/2000/svg')
    return ET.tostring(root,encoding='unicode')


def pdf_from_svg(svg, width_in, height_in, dpi):
    from matplotlib.figure import Figure
    from matplotlib import rc_context
    from matplotlib.lines import Line2D
    from matplotlib.patches import Rectangle, Polygon, Circle
    from app.paper_style import current
    root=ET.fromstring(svg);width=width_in*dpi;height=height_in*dpi
    figure=Figure(figsize=(width_in,height_in),facecolor='white')
    ax=figure.add_axes((0,0,1,1));ax.set_xlim(0,width);ax.set_ylim(height,0);ax.set_axis_off()
    scale=72/dpi
    classes={'grid':{'stroke':'#e1e0d9','stroke-width':'1.2'},
             'axis':{'stroke':'#898781','stroke-width':'3'},'tick':{'fill':'#898781'}}
    for order,node in enumerate(root):
        tag=node.tag.rsplit('}',1)[-1]
        attrs={**classes.get(node.get('class'),{}),**node.attrib}
        for pair in attrs.get('style','').split(';'):
            if ':' in pair:
                key,value=pair.split(':',1);attrs[key]=value
        def num(key,default=0): return float(str(attrs.get(key,default)).removesuffix('px'))
        color=attrs.get('fill','none');stroke=attrs.get('stroke','none');lw=num('stroke-width',1)*scale
        if tag=='line': ax.add_line(Line2D([num('x1'),num('x2')],[num('y1'),num('y2')],color=stroke,linewidth=lw,zorder=order))
        elif tag in ('rect','circle','polygon'):
            options=dict(facecolor=color,edgecolor=stroke,linewidth=lw,zorder=order,
                         alpha=num('fill-opacity',1))
            if tag=='rect': shape=Rectangle((num('x'),num('y')),num('width'),num('height'),**options)
            elif tag=='circle': shape=Circle((num('cx'),num('cy')),num('r'),**options)
            else: shape=Polygon([tuple(map(float,pair.split(','))) for pair in attrs['points'].split()],**options)
            ax.add_patch(shape)
        elif tag=='text':
            family=attrs.get('font-family','Arial').split(',')[0]
            rotation=90 if attrs.get('transform','').startswith('rotate(-90') else 0
            ax.text(num('x'),num('y'),node.text or '',fontsize=num('font-size',9*dpi/72)*scale,
                    fontfamily=[family,'Microsoft YaHei','DejaVu Sans'],
                    fontweight=attrs.get('font-weight','normal'),color=attrs.get('fill','#111111'),
                    ha={'middle':'center','end':'right'}.get(attrs.get('text-anchor'),'left'),
                    va='baseline',rotation=rotation,rotation_mode='anchor',clip_on=False,zorder=order)
    stream=io.BytesIO()
    with rc_context({'pdf.fonttype':42,'ps.fonttype':42,'axes.unicode_minus':False}):
        figure.savefig(stream,format='pdf',facecolor='white')
    figure.clear()
    return stream.getvalue()
