"""Install Jinja from source using the existing Android MarkupSafe recipe.

During pip's binary-only dry run the target site-packages are ignored, so
resolving Jinja there also tries to fetch a nonexistent Android MarkupSafe wheel.
"""
from pythonforandroid.recipe import PyProjectRecipe


class Jinja2Recipe(PyProjectRecipe):
    version = '3.1.6'
    url = ('https://files.pythonhosted.org/packages/df/bf/'
           'f7da0350254c0ed7c72f3e33cef02e048281fec7ecec5f032d4aac52226b/jinja2-{version}.tar.gz')
    sha256sum = '0137fb05990d35f1275a587e9aee6d56da821fc83491a0fb838183be43f66d6d'
    depends = ['markupsafe']


recipe = Jinja2Recipe()
