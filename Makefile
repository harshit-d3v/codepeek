libpeek.so: $(wildcard *.blood)
	blood check
	blood test
	blood build codepeek --emit cdylib --emit-header peek.h -o libpeek.so

.PHONY: test verify
test: libpeek.so
	blood test
	python3 -m unittest discover -s tests -v

verify: test
	blood check
	blood lint
	./codepeek doctor

.PHONY: e2e
e2e: libpeek.so
	python3 -m unittest discover -s tests -p test_end_to_end.py -v
	python3 -m unittest discover -s tests -p test_mcp_batch.py -v
	python3 -m unittest discover -s tests -p test_adaptive.py -v
